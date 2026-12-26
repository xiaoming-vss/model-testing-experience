"""Validate the recorded UI workflow before fetching skills or source code."""

from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.models.task import Task

RECORDED_VERSION = "ui_recorded/1.0"


def validate_ui_stage_task(task: Task) -> None:
    if task.payload.metadata.get("uiWorkflowVersion") != RECORDED_VERSION:
        raise UserFacingError("不支持的 UI 工作流版本")
    if task.current_stage != "ui_yaml":
        raise UserFacingError("录制式 UI 生成仅支持 ui_yaml 阶段")
    if not task.checkpoint_enabled:
        raise UserFacingError("录制式 UI 生成需要启用人工审核")
