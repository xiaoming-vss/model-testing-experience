"""Cancel the async execution of one task from its lease monitor."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar


class LeaseLostError(BaseException):
    """Control-flow exit which must bypass executor failure and fallback handlers."""


_scope: ContextVar[TaskCancellation | None] = ContextVar("task_cancellation", default=None)


class TaskCancellation:
    def __init__(self, lease_lost: Callable[[], bool]) -> None:
        self._lease_lost = lease_lost
        self._lost = threading.Event()
        self._lock = threading.Lock()
        self._calls: set[tuple[asyncio.AbstractEventLoop, asyncio.Task]] = set()

    @contextmanager
    def bind(self) -> Iterator[None]:
        token = _scope.set(self)
        try:
            yield
        finally:
            _scope.reset(token)

    def is_set(self) -> bool:
        return self._lost.is_set()

    def ensure_active(self) -> None:
        if self.is_set() or self._lease_lost():
            raise LeaseLostError

    def wait(self, timeout: float) -> bool:
        return self._lost.wait(timeout)

    def cancel(self) -> bool:
        with self._lock:
            if self._lost.is_set():
                return False
            self._lost.set()
            for loop, task in self._calls:
                loop.call_soon_threadsafe(task.cancel)
            return True

    @contextmanager
    def watch(self) -> Iterator[None]:
        task = asyncio.current_task()
        assert task is not None
        call = (asyncio.get_running_loop(), task)
        with self._lock:
            self.ensure_active()
            self._calls.add(call)
        try:
            yield
        finally:
            with self._lock:
                self._calls.remove(call)


def ensure_task_active() -> None:
    if (scope := _scope.get()) is not None:
        scope.ensure_active()


def run_task_async[T](operation: Awaitable[T]) -> T:
    """Run a task's async workflow, including all cleanup, before releasing its slot."""
    scope = _scope.get()

    async def run() -> T:
        if scope is None:
            return await operation
        try:
            with scope.watch():
                return await operation
        except LeaseLostError:
            if asyncio.iscoroutine(operation):
                operation.close()
            raise

    try:
        result = asyncio.run(run())
    except (Exception, asyncio.CancelledError, BaseExceptionGroup):
        if scope is not None and scope.is_set():
            raise LeaseLostError from None
        raise
    if scope is not None and scope.is_set():
        raise LeaseLostError
    return result
