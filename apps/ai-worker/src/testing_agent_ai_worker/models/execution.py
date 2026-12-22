"""Execution lifecycle models for task reporting."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field, PrivateAttr

from .task import Task


class TaskStatus(str, Enum):
    SUCCESS = "success"
    FAILED = "failed"
    ERROR = "error"
    # Reserved for protocol compatibility. AI tasks have no stop signal and
    # this worker never publishes canceled itself.
    CANCELED = "canceled"


class TaskResult(BaseModel):
    task_id: str
    attempt_id: str = ""
    generate_task_id: str = ""
    status: TaskStatus
    intermediate_json_text: str = ""
    output_yaml: str = ""
    result_summary_json: str = ""
    error_message: str | None = None
    started_at: datetime
    finished_at: datetime
    # Local acknowledgement metadata, never part of the platform result.
    _completed_batch: Path | None = PrivateAttr(default=None)

    @classmethod
    def failed(cls, task: Task, started_at: datetime, message: str) -> TaskResult:
        return cls(
            task_id=task.task_id,
            attempt_id=task.attempt_id,
            generate_task_id=task.generate_task_id,
            status=TaskStatus.FAILED,
            error_message=message,
            started_at=started_at,
            finished_at=datetime.now().astimezone(),
        )


class TaskProgress(BaseModel):
    task_id: str
    attempt_id: str = ""
    current_stage: str = ""
    stage_status: str = ""
    intermediate_json_text: str = ""
    result_summary_json: str = ""
    local_only: bool = Field(default=False, exclude=True)


class TaskCheckpoint(BaseModel):
    task_id: str
    attempt_id: str
    current_stage: str
    intermediate_json_text: str
    result_summary_json: str = ""

    def legacy_progress(self) -> TaskProgress:
        return TaskProgress(**self.model_dump(), stage_status="waiting_review")


@dataclass(frozen=True)
class TaskReporter:
    progress: Callable[[TaskProgress], None]
    checkpoint: Callable[[TaskCheckpoint], None]

    def __call__(self, event: TaskProgress) -> None:
        self.progress(event)


def report_checkpoint(report: Callable[[TaskProgress], None], checkpoint: TaskCheckpoint) -> None:
    if isinstance(report, TaskReporter):
        report.checkpoint(checkpoint)
    else:
        report(checkpoint.legacy_progress())
