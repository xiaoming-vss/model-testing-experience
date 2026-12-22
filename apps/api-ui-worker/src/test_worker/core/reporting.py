"""Delivering finished results to the control plane.

A failed delivery is not an execution failure: it is never reported as an
``error`` result. The control plane ends the attempt through its lease state.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextvars import ContextVar
from datetime import datetime, timezone
from threading import Event, Lock
from typing import Any


class ExecutionLeaseLost(Exception):
    """This worker's execution authority ended; ``status_code`` is None for a local expiry."""

    def __init__(self, status_code: int | None = None) -> None:
        super().__init__("执行租约已失效")
        self.status_code = status_code


class ReportAttempt:
    """One claim. asyncio.to_thread copies the context and shares this revocation state."""

    def __init__(
        self, task_id: str, expired: Callable[[], bool], headers: dict[str, str] | None
    ):
        self.task_id = task_id
        self.expired = expired
        self.headers = dict(headers or {})
        self.uploaded: dict[tuple[str, str, str], str] = {}
        self.lock = Lock()
        self.closed = False

    def check(self, task_id: str) -> None:
        canceled = _report_canceled.get()
        if (
            self.closed
            or self.task_id != task_id
            or self.expired()
            or (canceled and canceled.is_set())
        ):
            raise ExecutionLeaseLost()

    def close(self) -> None:
        with self.lock:
            self.closed = True
            self.uploaded.clear()


current_attempt: ContextVar[ReportAttempt | None] = ContextVar(
    "report_attempt", default=None
)


_report_canceled: ContextVar[Event | None] = ContextVar("report_canceled", default=None)


async def report_in_thread(
    task_id: str, report: Callable[..., Any], *args: Any
) -> None:
    """Revoke only this queued/in-flight call, leaving a later stop report possible."""
    canceled = Event()
    token = _report_canceled.set(canceled)

    def send() -> None:
        attempt = current_attempt.get()
        if attempt:
            attempt.check(task_id)
        report(*args)

    try:
        await asyncio.to_thread(send)
    finally:
        canceled.set()
        _report_canceled.reset(token)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ReportDeliveryError(Exception):
    """Execution finished but its result or artifacts could not be delivered."""

    def __init__(self, task_id: str, error: BaseException) -> None:
        self.task_id = task_id
        self.error_type = type(error).__name__
        self.status_code = getattr(error, "status_code", None)
        message = (
            f"result delivery failed: task_id={task_id} error_type={self.error_type}"
        )
        if isinstance(self.status_code, int):
            message += f" status_code={self.status_code}"
        super().__init__(message)


async def deliver(task_id: str, report: Callable[..., Any], *args: Any) -> None:
    """Run one blocking report; any failure becomes a delivery error for ``task_id``."""
    try:
        await report_in_thread(task_id, report, *args)
    except Exception as error:
        raise ReportDeliveryError(task_id, error) from error
