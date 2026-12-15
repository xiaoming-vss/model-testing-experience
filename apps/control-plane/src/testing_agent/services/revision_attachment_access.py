"""Authorize an image attached to the active AI run for its worker."""

from testing_agent.core.errors import AppError, ErrForbidden, ErrNotFound, ErrWorkerLeaseLost
from testing_agent.services.revision_attachments import (
    REVISION_ATTACHMENT_RESOURCE_TYPE,
    REVISION_IMAGE_CONTENT_TYPES,
)
from testing_agent.services.stored_file import StoredFileService
from testing_agent.services.worker import find_task
from testing_agent.services.worker_domains.read_access import ensure_read_lease
from testing_agent.services.worker_task import WorkerTaskService


async def revision_attachment_ticket(
    task_id: str,
    file_id: str,
    worker_id: str,
    service: WorkerTaskService,
    files: StoredFileService,
) -> dict:
    """Return a fresh download ticket for a revision image owned by this run."""
    task = await find_task(service.repository.session, "ai", task_id)
    if task.task_type not in {
        "requirement_analysis",
        "functional_case_generate",
        "api_case_generate",
        "perf_case_generate",
    }:
        raise ErrNotFound()
    if task.worker_id != worker_id:
        raise ErrForbidden()
    from testing_agent.services.stage_storage.worker_service import DirectStageWorkerService

    try:
        ensure_read_lease(task)
        authority = await DirectStageWorkerService(service.repository.session).authorize_read(task)
        config = authority.input_snapshot.get("config") or {}
        attachments = config.get("revisionAttachments") if isinstance(config, dict) else None
        if not isinstance(attachments, list) or not any(
            isinstance(item, dict) and item.get("fileId") == file_id for item in attachments
        ):
            raise ErrNotFound()
        image = await files.get(file_id)
        if (
            image.project_id != authority.task.project_id
            or image.resource_type != REVISION_ATTACHMENT_RESOURCE_TYPE
            or image.resource_id != authority.attempt_id
            or image.purpose != "attachment"
            or image.status != "attached"
            or image.content_type not in REVISION_IMAGE_CONTENT_TYPES
        ):
            raise ErrNotFound()
        ensure_read_lease(task)
        ticket = await files.ticket(image)
        ensure_read_lease(task)
        return ticket
    except AppError as exc:
        if exc.code == ErrWorkerLeaseLost.code:
            raise ErrForbidden() from exc
        raise
