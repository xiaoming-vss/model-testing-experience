"""Batch checkpoints keep lease checks local and logs free of artifact data."""

import logging
from collections.abc import Callable
from typing import Any

from testing_agent_ai_worker.models.execution import TaskProgress
from testing_agent_ai_worker.models.task import Task

LOGGER = logging.getLogger("testing_agent_ai_worker")


def check_batch(
    task: Task,
    stage: str,
    event: dict[str, Any],
    report: Callable[[TaskProgress], None],
) -> None:
    report(
        TaskProgress(
            task_id=task.task_id,
            attempt_id=task.attempt_id,
            current_stage=stage,
            local_only=True,
        )
    )
    LOGGER.info(
        "model_batch task_id=%s attempt_id=%s stage=%s status=%s "
        "batch_index=%s batch_count=%s repair_attempt=%s",
        task.task_id,
        task.attempt_id,
        stage,
        event.get("status"),
        event.get("batchIndex", event.get("batch")),
        event.get("batchCount"),
        event.get("repairAttempt"),
    )
