from __future__ import annotations

from fastapi import APIRouter, Depends, Response

from testing_agent.api.deps import verify_worker_token
from testing_agent.modules.workers.handlers.ai_worker import (
    claim_task,
    complete_task,
    create_ui_draft,
    get_checkpoint_receipt,
    get_snapshot,
    get_ui_draft,
    gitlab_credentials,
    heartbeat,
    llm_credentials,
    mark_started,
    report_progress,
    report_ui_live_preview,
    requirement_document,
    requirement_image,
    resolve_ui_environment,
    revision_attachment,
    submit_checkpoint,
    ui_surface_browser,
)
from testing_agent.modules.workers.handlers.worker_skills import skill_file, skill_manifest
from testing_agent.schemas.stored_file import FileDownloadTicket
from testing_agent.schemas.ui_draft_replay import UiDraftCreated, UiDraftResult
from testing_agent.schemas.ui_recorded_live import UiRecordedLivePreviewAck
from testing_agent.schemas.ui_variables import ResolveUiRunVariablesResponse
from testing_agent.schemas.workers import (
    AiCheckpointAck,
    AiCheckpointRequest,
    AiHeartbeatAck,
    AiWorkerClaimPayload,
    WorkerGitlabCredentialsResponse,
    WorkerLlmCredentialsResponse,
    WorkerSnapshotResponse,
)

router = APIRouter(prefix="/ai-worker", dependencies=[Depends(verify_worker_token)])

router.post(
    "/tasks/claim",
    response_model=AiWorkerClaimPayload,
    response_model_exclude_none=True,
)(claim_task)
router.get("/tasks/{task_id}/snapshot", response_model=WorkerSnapshotResponse)(get_snapshot)
router.post("/tasks/{task_id}/started", status_code=204)(mark_started)
router.post(
    "/tasks/{task_id}/heartbeat",
    response_model=AiHeartbeatAck,
    responses={204: {"description": "Legacy heartbeat acknowledgement"}},
)(heartbeat)
router.post("/tasks/{task_id}/completed", status_code=204)(complete_task)
router.get(
    "/tasks/{task_id}/llm-credentials",
    response_model=WorkerLlmCredentialsResponse,
)(llm_credentials)
router.get(
    "/tasks/{task_id}/gitlab-credentials",
    response_model=WorkerGitlabCredentialsResponse,
)(gitlab_credentials)
router.get(
    "/tasks/{task_id}/requirement-document",
    response_class=Response,
    responses={200: {"content": {"application/json": {}}}},
)(requirement_document)
router.get("/tasks/{task_id}/ui-surface-browser")(ui_surface_browser)
router.post("/tasks/{task_id}/ui-draft-replay", response_model=UiDraftCreated)(create_ui_draft)
router.get("/tasks/{task_id}/ui-draft-replay/{run_id}", response_model=UiDraftResult)(get_ui_draft)
router.post(
    "/tasks/{task_id}/ui-env-variables/resolve", response_model=ResolveUiRunVariablesResponse
)(resolve_ui_environment)
router.post("/tasks/{task_id}/live-preview", response_model=UiRecordedLivePreviewAck)(
    report_ui_live_preview
)
router.patch("/tasks/{task_id}/progress", status_code=204)(report_progress)
router.post(
    "/tasks/{task_id}/checkpoints/{stage}",
    response_model=AiCheckpointAck,
    responses={503: {"description": "Checkpoint signing key unavailable"}},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": AiCheckpointRequest.model_json_schema()}},
        }
    },
)(submit_checkpoint)
router.get(
    "/tasks/{task_id}/checkpoints/{stage}",
    response_model=AiCheckpointAck,
    openapi_extra={
        "parameters": [
            {"in": "header", "name": name, "required": True, "schema": {"type": "string"}}
            for name in ("X-Worker-Id", "X-Attempt-Id", "X-Checkpoint-Digest")
        ]
    },
)(get_checkpoint_receipt)


router.get("/tasks/{task_id}/skills/{name}")(skill_manifest)
router.get("/tasks/{task_id}/skills/{name}/files/{file_id}")(skill_file)

router.get(
    "/tasks/{task_id}/requirement-images/{file_id}",
    response_model=FileDownloadTicket,
)(requirement_image)

router.get(
    "/tasks/{task_id}/revision-attachments/{file_id}",
    response_model=FileDownloadTicket,
)(revision_attachment)
