"""Coordinate process-group creation with immediate SIGTERM shutdown."""

import os
import signal
import subprocess
import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager


def kill_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


class ChildRegistry:
    def __init__(self) -> None:
        self.pids: set[int] = set()
        self._lock = threading.RLock()
        self._starting = 0
        self._exit: Callable[[], None] | None = None

    def ensure_running(self) -> None:
        if self._exit is not None:
            raise RuntimeError("Worker shutting down")

    @contextmanager
    def spawning(self) -> Iterator[None]:
        # A signal may interrupt Popen on the main thread. Never wait in the
        # handler for the interrupted frame or its asyncio loop to resume.
        with self._lock:
            self.ensure_running()
            self._starting += 1
        try:
            yield
        finally:
            with self._lock:
                self._starting -= 1
                if not self._starting and self._exit is not None:
                    self._exit()

    def register(self, pid: int) -> bool:
        with self._lock:
            self.pids.add(pid)
            if self._exit is None:
                return True
            kill_group(pid)
            self.pids.discard(pid)
            return False

    def discard(self, pid: int) -> None:
        with self._lock:
            self.pids.discard(pid)

    def shutdown(self, finish: Callable[[], None]) -> None:
        with self._lock:
            if self._exit is not None:
                return
            self._exit = finish
            for pid in tuple(self.pids):
                kill_group(pid)
            if not self._starting:
                finish()


children = ChildRegistry()


def run_child(
    command: Sequence[str], *, env: dict[str, str] | None, timeout: float, cwd: str | None = None
) -> subprocess.CompletedProcess[str]:
    with children.spawning():
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            start_new_session=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if not children.register(process.pid):
            process.communicate()
            raise RuntimeError("Worker shutting down")
    try:
        stdout, stderr = process.communicate(timeout=timeout)
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
    except BaseException:
        kill_group(process.pid)
        process.communicate()
        raise
    finally:
        children.discard(process.pid)
