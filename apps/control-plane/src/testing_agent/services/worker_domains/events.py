from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from testing_agent.core.enums import RUN_ACTIVE_STATUSES, RUN_CLOSED_STATUSES, RunStatus
from testing_agent.core.errors import ErrBadRequest
from testing_agent.core.tracing import bind_task
from testing_agent.core.utc import as_utc
from testing_agent.core.worker_protocol import WORKER_PROTOCOL_LOGGER
from testing_agent.domain.suite_run_items import ITEM_COUNT_FIELDS
from testing_agent.domain.worker_context import (
    AiWorkerContext,
    ApiWorkerContext,
    PerfWorkerContext,
    UiWorkerContext,
    WorkerExecutionContext,
)
from testing_agent.models.api_collection_run import ApiCollectionRun, ApiCollectionRunItem
from testing_agent.models.ui_test_suite_run import UiTestSuiteRun, UiTestSuiteRunItem
from testing_agent.models.worker_task import WorkerTask
from testing_agent.schemas.workers import (
    WorkerClaimRequest,
    WorkerTaskEventRequest,
)

LEASE_SECONDS = 30
PERF_LEASE_SECONDS = 60


def final_run_status(status: str | None) -> str:
    if status is None or status in {"", "completed", "passed", "success"}:
        return "success"
    if status in {"failed", "failure"}:
        return "failed"
    return status


def task_payload(task: WorkerTask, context: WorkerExecutionContext | None) -> dict[str, Any]:
    return {
        "taskId": task.task_id,
        "taskType": task.task_type,
        "domain": task.domain,
        "runId": task.run_id,
        "suiteId": context.suite_id if isinstance(context, UiWorkerContext) else None,
        "caseId": context.case_id
        if isinstance(context, (ApiWorkerContext, UiWorkerContext, PerfWorkerContext))
        else None,
        "collectionRunId": context.collection_run_id
        if isinstance(context, ApiWorkerContext)
        else None,
        "collectionId": context.collection_id if isinstance(context, ApiWorkerContext) else None,
        "generateTaskId": context.generate_task_id
        if isinstance(context, AiWorkerContext)
        else None,
        "status": task.status,
    }


def json_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def parse_event_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return as_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except (ValueError, OverflowError):
        return None


def record_queue_wait(task: WorkerTask) -> None:
    """Observe committed first claims only. Replays must not contribute extra samples."""
    bind_task(task)
    created_at = getattr(task, "created_at", None)
    if task.heartbeat_at is None or not isinstance(created_at, datetime):
        return
    elapsed = as_utc(task.heartbeat_at) - as_utc(created_at)
    logging.getLogger(WORKER_PROTOCOL_LOGGER).info(
        json_text(
            {
                "metric": "worker_queue_wait_ms",
                "domain": task.domain,
                "task_id": task.task_id,
                "run_id": task.run_id,
                "value": max(0, int(elapsed.total_seconds() * 1000)),
            }
        )
    )


async def update_task_claimed(
    task: WorkerTask,
    body: WorkerClaimRequest,
    *,
    lease_seconds: int = LEASE_SECONDS,
) -> None:
    task.worker_id = body.worker_id
    task.status = RunStatus.CLAIMED.value
    renew_task_lease(task, lease_seconds)


def renew_task_lease(task: WorkerTask, lease_seconds: int = LEASE_SECONDS) -> datetime:
    now = datetime.now(UTC)
    task.heartbeat_at = now
    task.lease_expires_at = now + timedelta(seconds=lease_seconds)
    return now


async def apply_event_to_task(
    task: WorkerTask,
    body: WorkerTaskEventRequest,
    status: str | None,
    *,
    lease_seconds: int = LEASE_SECONDS,
) -> None:
    now = renew_task_lease(task, lease_seconds)
    task.worker_id = body.worker_id
    if status:
        task.status = status
    if body.started_at:
        task.started_at = parse_event_time(body.started_at)
    if body.finished_at or status in {"success", "failed", "error", "completed", "canceled"}:
        task.finished_at = parse_event_time(body.finished_at) or now
    if body.error_message is not None:
        task.error_message = body.error_message


def ensure_final_status(status: str | None, allowed: set[str]) -> str:
    value = final_run_status(status)
    if value not in allowed:
        raise ErrBadRequest()
    return value


ITEM_STARTABLE_STATUSES = RUN_ACTIVE_STATUSES - {RunStatus.RUNNING.value}
ITEM_RESULT_STATUSES = set(ITEM_COUNT_FIELDS) - {"passed"}


def start_suite_item(
    task: WorkerTask, item: ApiCollectionRunItem | UiTestSuiteRunItem, body: WorkerTaskEventRequest
) -> None:
    if task.status not in RUN_CLOSED_STATUSES and item.status in ITEM_STARTABLE_STATUSES:
        item.status = RunStatus.RUNNING.value
        item.started_at = parse_event_time(body.started_at) or datetime.now(UTC)


def can_complete_suite_item(
    task: WorkerTask, item: ApiCollectionRunItem | UiTestSuiteRunItem
) -> bool:
    return task.status not in RUN_CLOSED_STATUSES and item.status in RUN_ACTIVE_STATUSES


def add_item_result_count(run: ApiCollectionRun | UiTestSuiteRun, status: str) -> None:
    # Only an active item can finish, so its prior status had no result count.
    if field := ITEM_COUNT_FIELDS.get(status):
        setattr(run, field, getattr(run, field) + 1)
