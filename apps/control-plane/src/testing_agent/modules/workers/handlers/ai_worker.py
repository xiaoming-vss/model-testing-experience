from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, Query, Request
from fastapi.responses import JSONResponse, Response

from testing_agent.api.ai_checkpoint import (
    checkpoint_body,
    checkpoint_receipt_headers,
    legacy_checkpoint_digest,
)
from testing_agent.api.deps import get_file_service, get_worker_task_service
from testing_agent.api.worker_read import ai_read_identity, single_identity_value
from testing_agent.core.errors import ErrBadRequest, dynamic_error
from testing_agent.schemas.ui_draft_replay import UiDraftReplayRequest, UiEnvironmentResolveRequest
from testing_agent.schemas.ui_recorded_live import UiRecordedLivePreviewRequest
from testing_agent.schemas.workers import (
    AiCheckpointAck,
    AiCheckpointRequest,
    AiHeartbeatAck,
    AiWorkerClaimPayload,
    AiWorkerProgressRequest,
    AiWorkerTaskEventRequest,
    WorkerClaimRequest,
    WorkerProgressRequest,
    WorkerTaskEventRequest,
)
from testing_agent.services.stored_file import StoredFileService
from testing_agent.services.worker_domains.read_access import ReadIdentity
from testing_agent.services.worker_task import WorkerTaskService


def _event_body(body: AiWorkerTaskEventRequest) -> WorkerTaskEventRequest:
    data = body.model_dump()
    data["run_id"] = data.pop("attempt_id")
    return WorkerTaskEventRequest(**data)


def _progress_body(body: AiWorkerProgressRequest) -> WorkerProgressRequest:
    data = body.model_dump()
    data["run_id"] = data.pop("attempt_id")
    return WorkerProgressRequest(**data)


async def claim_task(
    body: WorkerClaimRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    payload = await service.claim("ai", body)
    if payload is None:
        return Response(status_code=204)
    data = dict(payload)
    attempt_id = data.get("attemptId")
    if not isinstance(attempt_id, str) or not attempt_id.strip():
        raise dynamic_error(
            ErrBadRequest,
            "AI 任务缺少 attemptId，请确认控制面与 Worker 版本一致",
        )
    data["attempt_id"] = attempt_id
    return AiWorkerClaimPayload(**data)


async def get_snapshot(
    task_id: str,
    identity: ReadIdentity | None = Depends(ai_read_identity),
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    return await service.snapshot("ai", task_id, identity)


async def mark_started(
    task_id: str,
    body: AiWorkerTaskEventRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    await service.started("ai", task_id, _event_body(body))
    return Response(status_code=204)


async def heartbeat(
    task_id: str,
    body: AiWorkerTaskEventRequest,
    ack_version: Annotated[list[str] | None, Header(alias="X-AI-Heartbeat-Ack")] = None,
    service: WorkerTaskService = Depends(get_worker_task_service),
) -> AiHeartbeatAck | Response:
    version = single_identity_value(ack_version or [], 1)
    if version not in {None, "1"}:
        raise ErrBadRequest()
    if version == "1" and (
        ("task_id" in body.model_fields_set and not body.task_id)
        or ("attempt_id" in body.model_fields_set and not body.attempt_id)
    ):
        raise ErrBadRequest()
    result = await service.heartbeat("ai", task_id, _event_body(body))
    if version == "1":
        return AiHeartbeatAck.model_validate(result)
    return Response(status_code=204)


async def complete_task(
    task_id: str,
    body: AiWorkerTaskEventRequest,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    await service.complete("ai", task_id, _event_body(body))
    return Response(status_code=204)


async def llm_credentials(
    task_id: str,
    identity: ReadIdentity | None = Depends(ai_read_identity),
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    return await service.llm_credentials(task_id, identity)


async def gitlab_credentials(
    task_id: str,
    identity: ReadIdentity | None = Depends(ai_read_identity),
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    return await service.gitlab_credentials(task_id, identity)


async def create_ui_draft(
    task_id: str,
    body: UiDraftReplayRequest,
    identity: ReadIdentity | None = Depends(ai_read_identity),
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    return await (await service.draft_replay(task_id, identity)).create(body)


async def get_ui_draft(
    task_id: str,
    run_id: str,
    identity: ReadIdentity | None = Depends(ai_read_identity),
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    return await (await service.draft_replay(task_id, identity)).result(run_id)


async def resolve_ui_environment(
    task_id: str,
    body: UiEnvironmentResolveRequest,
    identity: ReadIdentity | None = Depends(ai_read_identity),
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    return await (await service.draft_replay(task_id, identity)).resolve(body.names)


async def report_ui_live_preview(
    task_id: str,
    body: UiRecordedLivePreviewRequest,
    identity: ReadIdentity | None = Depends(ai_read_identity),
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    from testing_agent.services.ui_recorded_live_stream import publish_recorded_live_preview

    attempt_id = await service.ai_live_preview_attempt_id(task_id, identity)
    return await publish_recorded_live_preview(attempt_id, body)


async def ui_surface_browser(
    task_id: str,
    identity: ReadIdentity | None = Depends(ai_read_identity),
    service: WorkerTaskService = Depends(get_worker_task_service),
) -> JSONResponse:
    return JSONResponse(await service.ui_surface_browser(task_id, identity))


async def requirement_document(
    task_id: str,
    identity: ReadIdentity | None = Depends(ai_read_identity),
    service: WorkerTaskService = Depends(get_worker_task_service),
    files: StoredFileService = Depends(get_file_service),
) -> JSONResponse:
    return JSONResponse(await service.requirement_document_ticket(task_id, identity, files))


async def submit_checkpoint(
    task_id: str,
    stage: str,
    body: AiCheckpointRequest = Depends(checkpoint_body),
    service: WorkerTaskService = Depends(get_worker_task_service),
) -> AiCheckpointAck:
    return await service.submit_checkpoint(task_id, stage, body)


async def get_checkpoint_receipt(
    task_id: str,
    stage: str,
    identity: tuple[str, str, str] = Depends(checkpoint_receipt_headers),
    service: WorkerTaskService = Depends(get_worker_task_service),
) -> AiCheckpointAck:
    return await service.checkpoint_receipt(task_id, stage, *identity)


async def report_progress(
    task_id: str,
    body: AiWorkerProgressRequest,
    request: Request,
    service: WorkerTaskService = Depends(get_worker_task_service),
):
    progress = _progress_body(body)
    digest = await legacy_checkpoint_digest(request, progress)
    await service.progress(task_id, progress, checkpoint_digest_value=digest)
    return Response(status_code=204)


async def requirement_image(
    task_id: str,
    file_id: str,
    worker_id: str = Query(alias="workerId"),
    service: WorkerTaskService = Depends(get_worker_task_service),
    files=Depends(get_file_service),
) -> JSONResponse:
    from testing_agent.services.requirement_image import requirement_image_ticket

    ticket = await requirement_image_ticket(task_id, file_id, worker_id, service, files)
    return JSONResponse(ticket, headers={"Cache-Control": "no-store"})


async def revision_attachment(
    task_id: str,
    file_id: str,
    worker_id: str = Query(alias="workerId"),
    service: WorkerTaskService = Depends(get_worker_task_service),
    files=Depends(get_file_service),
) -> JSONResponse:
    from testing_agent.services.revision_attachment_access import revision_attachment_ticket

    ticket = await revision_attachment_ticket(task_id, file_id, worker_id, service, files)
    return JSONResponse(ticket, headers={"Cache-Control": "no-store"})
