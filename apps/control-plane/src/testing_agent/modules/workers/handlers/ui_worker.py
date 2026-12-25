from __future__ import annotations

from fastapi import Depends, Response

from testing_agent.api.deps import get_ui_worker_artifact_service, get_worker_task_service
from testing_agent.api.worker_read import execution_read_identity
from testing_agent.schemas.ui_recorded_live import UiRecordedLivePreviewRequest
from testing_agent.schemas.workers import WorkerClaimRequest, WorkerTaskEventRequest
from testing_agent.services.ui_worker_artifacts import UiWorkerArtifactService
from testing_agent.services.worker_domains.read_access import ReadIdentity
from testing_agent.services.worker_task import WorkerTaskService


async def claim_task(
    body: WorkerClaimRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    payload = await service.claim("ui", body)
    if payload is None:
        return Response(status_code=204)
    return payload


async def get_snapshot(
    task_id: str,
    identity: ReadIdentity | None = Depends(execution_read_identity),
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    return await service.snapshot("ui", task_id, identity)


async def mark_started(
    task_id: str,
    body: WorkerTaskEventRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    await service.started("ui", task_id, body)
    return Response(status_code=204)


async def heartbeat(
    task_id: str,
    body: WorkerTaskEventRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    await service.heartbeat("ui", task_id, body)
    return Response(status_code=204)


async def complete_task(
    task_id: str,
    body: WorkerTaskEventRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    await service.complete("ui", task_id, body)
    return Response(status_code=204)


async def mark_suite_item_started(
    task_id: str,
    item_id: str,
    body: WorkerTaskEventRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    await service.start_ui_suite_item(task_id, item_id, body)
    return Response(status_code=204)


async def complete_suite_item(
    task_id: str,
    item_id: str,
    body: WorkerTaskEventRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    await service.complete_ui_suite_item(task_id, item_id, body)
    return Response(status_code=204)


async def update_case_steps(
    task_id: str,
    body: WorkerTaskEventRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    await service.update_ui_steps(task_id, None, body)
    return Response(status_code=204)


async def update_suite_item_steps(
    task_id: str,
    item_id: str,
    body: WorkerTaskEventRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    await service.update_ui_steps(task_id, item_id, body)
    return Response(status_code=204)


async def control_state(
    task_id: str,
    worker_id: str,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    return await service.control_state("ui", task_id, worker_id)


async def report_ui_live_preview(
    task_id: str,
    body: UiRecordedLivePreviewRequest,
    identity: ReadIdentity | None = Depends(execution_read_identity),
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    from testing_agent.services.ui_recorded_live_stream import publish_recorded_live_preview

    attempt_id = await service.ui_live_preview_attempt_id(task_id, identity)
    return await publish_recorded_live_preview(attempt_id, body)


def bind_artifact_identity(
    identity: ReadIdentity | None = Depends(execution_read_identity),
    artifacts: UiWorkerArtifactService = Depends(get_ui_worker_artifact_service),
) -> None:
    # FastAPI shares this service only within the current request.
    artifacts.bind_identity(identity)
