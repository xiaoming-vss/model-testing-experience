from __future__ import annotations

from fastapi import APIRouter, Depends

from testing_agent.api.deps import verify_worker_token
from testing_agent.modules.workers.handlers.api_worker import download_ui_file
from testing_agent.modules.workers.handlers.ui_worker import (
    bind_artifact_identity,
    claim_task,
    complete_suite_item,
    complete_task,
    control_state,
    get_snapshot,
    heartbeat,
    mark_started,
    mark_suite_item_started,
    report_ui_live_preview,
    update_case_steps,
    update_suite_item_steps,
)
from testing_agent.modules.workers.handlers.worker_files import complete_artifact, initiate_artifact
from testing_agent.schemas.ui_recorded_live import UiRecordedLivePreviewAck
from testing_agent.schemas.workers import WorkerClaimPayload, WorkerSnapshotResponse

router = APIRouter(prefix="/ui-worker", dependencies=[Depends(verify_worker_token)])

router.post(
    "/tasks/claim",
    response_model=WorkerClaimPayload,
    response_model_exclude_none=True,
)(claim_task)
router.get("/tasks/{task_id}/snapshot", response_model=WorkerSnapshotResponse)(get_snapshot)
router.post("/tasks/{task_id}/started", status_code=204)(mark_started)
router.post("/tasks/{task_id}/heartbeat", status_code=204)(heartbeat)
router.post("/tasks/{task_id}/completed", status_code=204)(complete_task)
router.post("/tasks/{task_id}/suite-items/{item_id}/started", status_code=204)(
    mark_suite_item_started
)
router.post("/tasks/{task_id}/suite-items/{item_id}/completed", status_code=204)(
    complete_suite_item
)


router.post("/tasks/{task_id}/files/uploads", dependencies=[Depends(bind_artifact_identity)])(
    initiate_artifact
)
router.post(
    "/tasks/{task_id}/files/{file_id}/complete", dependencies=[Depends(bind_artifact_identity)]
)(complete_artifact)
router.get("/tasks/{task_id}/files/{file_id}")(download_ui_file)

router.post("/tasks/{task_id}/steps", status_code=204)(update_case_steps)
router.post("/tasks/{task_id}/suite-items/{item_id}/steps", status_code=204)(
    update_suite_item_steps
)

router.get("/tasks/{task_id}/control")(control_state)
router.post("/tasks/{task_id}/live-preview", response_model=UiRecordedLivePreviewAck)(
    report_ui_live_preview
)
