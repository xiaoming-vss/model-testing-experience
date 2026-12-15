from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Query, Response
from fastapi.responses import StreamingResponse

from testing_agent.api.deps import get_file_service, get_worker_task_service
from testing_agent.api.deps_testing import get_api_worker_file_service
from testing_agent.api.worker_read import execution_read_identity
from testing_agent.core.errors import success_payload
from testing_agent.core.object_storage import download_disposition
from testing_agent.schemas.workers import WorkerClaimRequest, WorkerTaskEventRequest
from testing_agent.services.api_worker_files import ApiWorkerFileService
from testing_agent.services.stored_file import StoredFileService
from testing_agent.services.ui_worker_files import download_ui_upload
from testing_agent.services.worker_domains.read_access import ReadIdentity
from testing_agent.services.worker_task import WorkerTaskService


async def claim_task(
    body: WorkerClaimRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    payload = await service.claim("api", body)
    if payload is None:
        return Response(status_code=204)
    return success_payload(payload)


async def get_snapshot(
    task_id: str,
    identity: ReadIdentity | None = Depends(execution_read_identity),
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    return success_payload(await service.snapshot("api", task_id, identity))


async def mark_started(
    task_id: str,
    body: WorkerTaskEventRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    return success_payload(await service.started("api", task_id, body))


async def heartbeat(
    task_id: str,
    body: WorkerTaskEventRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    return success_payload(await service.heartbeat("api", task_id, body))


async def complete_task(
    task_id: str,
    body: WorkerTaskEventRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    return success_payload(await service.complete("api", task_id, body))


async def mark_collection_item_started(
    task_id: str,
    item_id: str,
    body: WorkerTaskEventRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    return success_payload(await service.start_api_collection_item(task_id, item_id, body))


async def complete_collection_item(
    task_id: str,
    item_id: str,
    body: WorkerTaskEventRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    return success_payload(await service.complete_api_collection_item(task_id, item_id, body))


async def control_state(
    task_id: str,
    worker_id: str,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    return await service.control_state("api", task_id, worker_id)


async def claim_api_ui_task(
    body: WorkerClaimRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    payload = await service.claim_api_ui(body)
    if payload is None:
        return Response(status_code=204)
    return success_payload(payload)


async def download_file(
    task_id: str,
    file_id: str,
    worker_id: Annotated[str, Query(alias="workerId", min_length=1, max_length=120)],
    service: ApiWorkerFileService = Depends(get_api_worker_file_service),
):
    row, body = await service.task_file(task_id, file_id, worker_id)
    return _stream_file(row, body)


async def download_ui_file(
    task_id: str,
    file_id: str,
    worker_id: Annotated[str, Query(alias="workerId", min_length=1, max_length=120)],
    files: StoredFileService = Depends(get_file_service),
):
    row, body = await download_ui_upload(files, task_id, file_id, worker_id)
    return _stream_file(row, body)


def _stream_file(row, body) -> StreamingResponse:
    return StreamingResponse(
        _iter_body(body),
        media_type=row.content_type,
        headers={
            "Cache-Control": "no-store",
            "Content-Length": str(row.size),
            "Content-Disposition": download_disposition(row.filename),
            "X-Content-SHA256": row.sha256,
        },
    )


def _iter_body(body) -> Iterator[bytes]:
    try:
        yield from body.iter_chunks(1024 * 1024)
    finally:
        body.close()
