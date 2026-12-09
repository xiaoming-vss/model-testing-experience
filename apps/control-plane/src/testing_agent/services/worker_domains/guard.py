"""Validate Worker lease and task identities."""

from datetime import UTC, datetime

from testing_agent.core.enums import RUN_TERMINAL_STATUSES
from testing_agent.core.errors import ErrBadRequest, ErrForbidden, ErrWorkerLeaseLost
from testing_agent.core.utc import as_utc
from testing_agent.models.worker_task import WorkerTask
from testing_agent.schemas.workers import WorkerTaskEventRequest


def ensure_worker_match(task, worker_id: str | None) -> None:
    if not worker_id or not worker_id.strip():
        raise ErrBadRequest()
    if not task.worker_id or task.worker_id != worker_id:
        raise ErrForbidden()
    ensure_worker_lease(task)


def ensure_worker_lease(task: WorkerTask) -> None:
    # 409, not 400: workers end the execution on it, while a 400 is a request they sent wrong.
    if task.status not in {"claimed", "running", "stopping"}:
        raise ErrWorkerLeaseLost()
    lease = getattr(task, "lease_expires_at", None)
    if lease is not None:
        lease = as_utc(lease)
        if lease <= datetime.now(UTC):
            raise ErrWorkerLeaseLost()


def ensure_event_identity(task: WorkerTask, body: WorkerTaskEventRequest) -> None:
    if (body.task_id and body.task_id != task.task_id) or (
        body.run_id and body.run_id != task.run_id
    ):
        raise ErrBadRequest()


def is_late_event(
    task: WorkerTask, body: WorkerTaskEventRequest, *, from_owner_only: bool = True
) -> bool:
    """Tell whether an event arrived for a task that has already finished.

    Supplied task and run IDs must match before checking the event owner.
    A terminal heartbeat only echoes IDs and does not renew the lease.
    """
    ensure_event_identity(task, body)
    if task.status not in RUN_TERMINAL_STATUSES:
        return False
    if from_owner_only:
        if not body.worker_id.strip():
            raise ErrBadRequest()
        if task.worker_id != body.worker_id:
            raise ErrForbidden()
    return True
