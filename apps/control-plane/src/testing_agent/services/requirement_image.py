"""Authorize a referenced image against the active requirement-analysis run."""

import asyncio

from testing_agent.core.errors import AppError, ErrForbidden, ErrNotFound, ErrWorkerLeaseLost
from testing_agent.domain.rich_text import extract_file_ids
from testing_agent.models.stored_file import StoredFile
from testing_agent.models.worker_task import WorkerTask
from testing_agent.services.stage_storage.worker_service import DirectStageWorkerService
from testing_agent.services.stored_file import StoredFileService
from testing_agent.services.worker import find_task
from testing_agent.services.worker_domains.read_access import ensure_read_lease
from testing_agent.services.worker_task import WorkerTaskService


async def _image_source(
    task_id: str, file_id: str, worker_id: str, service: WorkerTaskService, files: StoredFileService
) -> tuple[WorkerTask, StoredFile, StoredFile]:
    session = service.repository.session
    task = await find_task(session, "ai", task_id)
    if task.task_type != "requirement_analysis":
        raise ErrNotFound()
    try:
        if task.worker_id != worker_id:
            raise ErrForbidden()
        ensure_read_lease(task)
        authority = await DirectStageWorkerService(session).authorize_read(task)
    except AppError as exc:
        if exc.code == ErrWorkerLeaseLost.code:
            raise ErrForbidden() from exc
        raise
    requirement = await service.resolve_requirement_document(task, authority)
    if requirement.document_type != "richtext":
        raise ErrNotFound()
    document = await files.get(requirement.document_file_id)
    image = await files.get(file_id)
    for row, purpose in ((document, "requirement"), (image, "attachment")):
        if (
            row.project_id != authority.task.project_id
            or row.resource_type != "requirement"
            or row.resource_id != requirement.requirement_id
            or row.purpose != purpose
            or row.status != "attached"
        ):
            raise ErrNotFound()
    if image.content_type not in {"image/png", "image/jpeg"} or (
        requirement.document_hash and requirement.document_hash != document.sha256
    ):
        raise ErrNotFound()
    return task, document, image


async def requirement_image_ticket(
    task_id: str, file_id: str, worker_id: str, service: WorkerTaskService, files: StoredFileService
) -> dict:
    _, document, _ = await _image_source(task_id, file_id, worker_id, service, files)
    identity = (document.file_id, document.object_key, document.sha256)
    # Release the queue lock during S3 I/O, then reauthorize the current attachment.
    await service.repository.rollback()
    html = await asyncio.to_thread(files.storage.read_text, identity[1])
    if file_id not in extract_file_ids(html):
        raise ErrNotFound()
    task, document, image = await _image_source(task_id, file_id, worker_id, service, files)
    if (document.file_id, document.object_key, document.sha256) != identity:
        raise ErrNotFound()
    try:
        ensure_read_lease(task)
        ticket = await files.ticket(image)
        ensure_read_lease(task)
    except AppError as exc:
        raise ErrForbidden() from exc
    return ticket
