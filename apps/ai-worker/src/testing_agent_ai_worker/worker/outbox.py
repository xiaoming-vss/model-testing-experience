"""Local outbox for task results whose completion callback failed.

The control plane only accepts completion while the attempt still holds a valid
lease. This outbox therefore keeps results only for diagnostics and for retries
inside that lease window; an entry whose lease has expired is never delivered.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import math
import os
import re
import stat
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from testing_agent_ai_worker.models.execution import TaskResult, TaskStatus
from testing_agent_ai_worker.platform.http_client import RequestStartExpired, lease_rejected
from testing_agent_ai_worker.tasks.retention import cleanup_delivered_batch

DEFAULT_RETENTION_SECONDS = 7 * 24 * 60 * 60
# The AI claim and renewal paths in Control Plane grant at most 30 seconds.
PENDING_LEASE_GRACE_SECONDS = 60
MAX_PENDING_OBSERVATIONS = 4096
OUTBOX_VERSION = 3
_SCOPE_NAME = re.compile(r"v3-[a-f0-9]{64}")
_RECORD_NAME = re.compile(
    r"([A-Za-z0-9_.-]+\.[a-f0-9]{12})\.(?:json|rejected|expired|delivered|lock)"
)
_TEMP_NAME = re.compile(r"([A-Za-z0-9_.-]+\.[a-f0-9]{12})\.[a-z0-9_]+\.tmp")
_LEGACY_TEMP_NAME = re.compile(r"\.result-[a-z0-9_]+\.tmp")
LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OutboxEntry:
    result: TaskResult
    lease_deadline: float | None
    checkpoint_failure: bool = False
    completed_batch: Path | None = None


@dataclass(frozen=True, slots=True)
class OutboxDrain:
    delivered: int = 0
    failed: int = 0
    expired: int = 0
    discarded: int = 0
    rejected: int = 0


@dataclass(frozen=True, slots=True)
class _PendingObservation:
    stamp: tuple[int, ...]
    reclaim_after: float


class _ScopedOutbox:
    """Store private files within a worker, platform and monotonic clock domain."""

    def __init__(
        self,
        directory: str | Path,
        *,
        worker_id: str,
        platform_url: str,
        endpoint_path: str,
        retention_seconds: float = DEFAULT_RETENTION_SECONDS,
    ) -> None:
        self._worker_id = worker_id
        endpoint = json.dumps([platform_url.rstrip("/"), endpoint_path])
        self._platform_identity = hashlib.sha256(endpoint.encode()).hexdigest()
        self.retention_seconds = max(0.0, retention_seconds)
        self._clock_identity = _clock_identity()
        binding = json.dumps(
            [worker_id, self._platform_identity, self._clock_identity or uuid4().hex]
        )
        scope = hashlib.sha256(binding.encode()).hexdigest()
        self.root = Path(directory)
        self.directory = self.root / f"v{OUTBOX_VERSION}-{scope}"
        self._sweep_lock = threading.Lock()
        self._pending_observations: dict[Path, _PendingObservation] = {}

    def _write_entry(self, target: Path, payload: dict) -> None:
        file_descriptor, temporary_name = tempfile.mkstemp(
            prefix=f"{target.stem}.",
            suffix=".tmp",
            dir=self.directory,
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(file_descriptor, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary, 0o600)
            os.replace(temporary, target)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise

    @contextmanager
    def _entry_lock(
        self, path: Path, *, blocking: bool = False, create: bool = False
    ) -> Iterator[bool]:
        lock = path.with_suffix(".lock")
        pending = path.with_suffix(".json")
        while True:
            try:
                fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            except FileNotFoundError:
                if not blocking and not create:
                    raise
                # The sweeper may have removed an empty scope before this save opened its lock.
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                continue
            with os.fdopen(fd, "wb") as handle:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
                except BlockingIOError:
                    yield False
                    return
                try:
                    current_inode = lock.stat(follow_symlinks=False)
                except FileNotFoundError:
                    continue
                # A waiter may still hold an open descriptor to a retired sidecar.
                if not os.path.samestat(os.fstat(fd), current_inode):
                    continue
                try:
                    yield True
                finally:
                    if not pending.exists():
                        lock.unlink(missing_ok=True)
                return

    def _local_lease_deadline(self, payload: dict) -> float | None:
        deadline = payload.get("leaseDeadlineMonotonic")
        if (
            self._clock_identity is not None
            and self._clock_identity == payload.get("clockIdentity")
            and isinstance(deadline, (int, float))
            and not isinstance(deadline, bool)
            and 0 <= deadline < math.inf
        ):
            return deadline
        return None

    def sweep(self, *, now: datetime | None = None) -> None:
        """Reclaim stale data without attempting delivery or creating new scopes."""
        current = _as_utc(now or datetime.now(UTC))
        with self._sweep_lock:
            observed: set[Path] = set()
            try:
                self._sweep(current, observed)
            finally:
                for path in self._pending_observations.keys() - observed:
                    del self._pending_observations[path]

    def _sweep(self, current: datetime, observed: set[Path]) -> None:
        cutoff = current.timestamp() - self.retention_seconds
        if not self.root.is_dir():
            return
        self._sweep_directory(self.root, current, cutoff, observed, legacy=True)
        for scope in self.root.iterdir():
            if not _SCOPE_NAME.fullmatch(scope.name) or scope.is_symlink() or not scope.is_dir():
                continue
            try:
                self._sweep_directory(scope, current, cutoff, observed, legacy=False)
            except FileNotFoundError:
                continue
            except OSError as exc:
                LOGGER.warning("outbox sweep failed for scope: error_type=%s", type(exc).__name__)
                continue
            try:
                scope.rmdir()
            except OSError:
                # A nonempty scope still holds data or a producer's lock.
                pass

    def _sweep_directory(
        self, directory: Path, now: datetime, cutoff: float, observed: set[Path], *, legacy: bool
    ) -> None:
        for path in directory.iterdir():
            match = _RECORD_NAME.fullmatch(path.name) or _TEMP_NAME.fullmatch(path.name)
            try:
                info = _old_file_stat(path, cutoff)
                if info is None:
                    continue
                if legacy and _LEGACY_TEMP_NAME.fullmatch(path.name):
                    # A v1 publisher writes and renames this file without a lock.
                    stamp = _file_stamp(info)
                    if not self._within_reclaim_grace(path, stamp, observed):
                        self._unlink_if_unchanged(path, stamp)
                elif match is not None:
                    pending = path.with_name(match[1] + ".json")
                    lock = _legacy_lock(pending) if legacy else self._entry_lock(pending)
                    with lock as acquired:
                        if not acquired:
                            continue
                        info = _old_file_stat(path, cutoff)
                        if info is None:
                            continue
                        if path.suffix == ".lock":
                            # The per-entry context retires an orphan on exit with inode checks.
                            continue
                        stamp = _file_stamp(info)
                        if path.suffix == ".json" and self._protect_pending(
                            path, now, stamp, observed
                        ):
                            continue
                        self._unlink_if_unchanged(path, stamp)
            except FileNotFoundError:
                continue
            except OSError as exc:
                LOGGER.warning("outbox sweep failed for entry: error_type=%s", type(exc).__name__)

    def _protect_pending(
        self,
        path: Path,
        now: datetime,
        stamp: tuple[int, ...],
        observed: set[Path],
    ) -> bool:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, RecursionError):
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        deadline = self._local_lease_deadline(payload)
        if deadline is not None and time.monotonic() < deadline:
            return True
        expiry = payload.get("leaseExpiresAt")
        if isinstance(expiry, str):
            try:
                if _as_utc(datetime.fromisoformat(expiry)) > now:
                    return True
            except (ValueError, OverflowError):
                pass
        if deadline is not None:
            return False
        return self._within_reclaim_grace(path, stamp, observed)

    def _within_reclaim_grace(
        self, path: Path, stamp: tuple[int, ...], observed: set[Path]
    ) -> bool:
        # Without a comparable deadline, wait a full lease after first observing
        # this exact file, regardless of wall-clock skew.
        monotonic_now = time.monotonic()
        observation = self._pending_observations.get(path)
        if observation is None or observation.stamp != stamp:
            if observation is None and len(self._pending_observations) >= MAX_PENDING_OBSERVATIONS:
                return True
            observation = _PendingObservation(stamp, monotonic_now + PENDING_LEASE_GRACE_SECONDS)
            self._pending_observations[path] = observation
        observed.add(path)
        return monotonic_now < observation.reclaim_after

    def _unlink_if_unchanged(self, path: Path, stamp: tuple[int, ...]) -> None:
        if _file_stamp(path.stat(follow_symlinks=False)) == stamp:
            path.unlink(missing_ok=True)
            self._pending_observations.pop(path, None)


class ResultOutbox(_ScopedOutbox):
    """Persist failed completion results without exposing their contents."""

    def __init__(
        self,
        directory: str | Path,
        *,
        worker_id: str,
        platform_url: str,
        completed_path: str,
        workspaces: Path | None = None,
        retention_seconds: float = DEFAULT_RETENTION_SECONDS,
    ) -> None:
        super().__init__(
            directory,
            worker_id=worker_id,
            platform_url=platform_url,
            endpoint_path=completed_path,
            retention_seconds=retention_seconds,
        )
        self._workspaces = workspaces
        self._recovery = threading.Condition()
        self._saved = self._polled = 0
        self._awaiting_attempt: set[Path] = set()

    def wait_for_save(self, timeout: float) -> None:
        with self._recovery:
            # Another process may still hold a pending entry's lock.
            interval = min(0.05, timeout) if self._awaiting_attempt else timeout
            self._recovery.wait_for(lambda: self._saved > self._polled, interval)

    def wait_for_recovery(self, timeout: float) -> bool:
        """Wait for current saves to be attempted or retired."""
        with self._recovery:
            pending = self._awaiting_attempt.copy()
            return self._recovery.wait_for(
                lambda: pending.isdisjoint(self._awaiting_attempt), timeout
            )

    def _finish_attempt(self, path: Path) -> None:
        with self._recovery:
            if path in self._awaiting_attempt:
                self._awaiting_attempt.remove(path)
                self._recovery.notify_all()

    def save(
        self,
        result: TaskResult,
        *,
        lease_deadline: float,
        rejected: bool = False,
        expired: bool = False,
        checkpoint_failure: bool = False,
    ) -> Path:
        """Write one result atomically with owner-only permissions."""

        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        target = self.directory / self._filename(result)
        if rejected:
            target = target.with_suffix(".rejected")
        elif expired or self._clock_identity is None:
            target = target.with_suffix(".expired")
        payload = {
            "version": OUTBOX_VERSION,
            "workerId": self._worker_id,
            "platformIdentity": self._platform_identity,
            "clockIdentity": self._clock_identity,
            "leaseDeadlineMonotonic": lease_deadline,
            "leaseExpiresAt": (
                datetime.now(UTC) + timedelta(seconds=lease_deadline - time.monotonic())
            ).isoformat(),
            "result": result.model_dump(mode="json"),
        }
        batch = result._completed_batch
        if batch is not None and self._workspaces and batch.is_relative_to(self._workspaces):
            payload["completedBatch"] = batch.relative_to(self._workspaces).as_posix()
        with self._entry_lock(target, blocking=True):
            if checkpoint_failure:
                # Recovery may follow either the write or the drain. Never reset
                # the original lease or resurrect a settled attempt.
                for suffix in (".json", ".delivered", ".rejected", ".expired"):
                    existing = target.with_suffix(suffix)
                    if existing.exists():
                        return existing
                payload["checkpointFailure"] = True
            self._write_entry(target, payload)
            if target.suffix != ".json":
                pending = target.with_suffix(".json")
                pending.unlink(missing_ok=True)
                self._finish_attempt(pending)
            else:
                with self._recovery:
                    self._awaiting_attempt.add(target)
                    self._saved += 1
                    self._recovery.notify_all()
        return target

    def drain(
        self,
        submit: Callable[[TaskResult, float], None],
        *,
        stopped: Callable[[], bool] | None = None,
    ) -> OutboxDrain:
        """Retry deliverable entries and retain expired or failed ones."""

        with self._recovery:
            self._polled = self._saved
            paths = sorted(set(self.directory.glob("*.json")) | self._awaiting_attempt)
        delivered = failed = expired = discarded = rejected = 0
        for path in paths:
            if stopped is not None and stopped():
                break
            try:
                with self._entry_lock(path) as acquired:
                    if not acquired:
                        continue
                    try:
                        entry = self._read_entry(path)
                    except (ValueError, TypeError, RecursionError):
                        path.unlink()
                        self._finish_attempt(path)
                        discarded += 1
                        continue
                    except FileNotFoundError:
                        # Valid pending files are removed by a peer only after processing.
                        self._finish_attempt(path)
                        continue
                    if entry is None:
                        self._finish_attempt(path)
                        continue
                    if entry.lease_deadline is None or time.monotonic() >= entry.lease_deadline:
                        path.replace(path.with_suffix(".expired"))
                        self._finish_attempt(path)
                        expired += 1
                        continue
                    try:
                        submit(entry.result, entry.lease_deadline)
                    except RequestStartExpired:
                        path.replace(path.with_suffix(".expired"))
                        expired += 1
                        continue
                    except Exception as exc:
                        if lease_rejected(exc):
                            path.replace(path.with_suffix(".rejected"))
                            rejected += 1
                        else:
                            failed += 1
                        continue
                    else:
                        if entry.checkpoint_failure:
                            # Atomic local receipt until the diagnostic retention sweep.
                            path.replace(path.with_suffix(".delivered"))
                        else:
                            path.unlink()
                        delivered += 1
                        cleanup_delivered_batch(entry.completed_batch)
                    finally:
                        self._finish_attempt(path)
            except FileNotFoundError:
                # A peer already processed this directory snapshot entry.
                continue
            except OSError:
                failed += 1
        return OutboxDrain(
            delivered=delivered,
            failed=failed,
            expired=expired,
            discarded=discarded,
            rejected=rejected,
        )

    def _read_entry(self, path: Path) -> OutboxEntry | None:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if (
            not isinstance(payload, dict)
            or payload.get("version") != OUTBOX_VERSION
            or payload.get("workerId") != self._worker_id
            or payload.get("platformIdentity") != self._platform_identity
            or payload.get("clockIdentity") != self._clock_identity
        ):
            return None
        result = TaskResult.model_validate(payload.get("result"))
        batch = payload.get("completedBatch")
        completed = None
        task_key = hashlib.sha256(result.task_id.encode()).hexdigest()[:24]
        if (
            self._workspaces
            and result.status == TaskStatus.SUCCESS
            and isinstance(batch, str)
            and re.fullmatch(
                rf"project-[a-f0-9]{{24}}/task-{task_key}/functional-batches/[a-f0-9]{{64}}", batch
            )
        ):
            completed = self._workspaces / batch
        return OutboxEntry(
            result=result,
            completed_batch=completed,
            lease_deadline=self._local_lease_deadline(payload),
            checkpoint_failure=payload.get("checkpointFailure") is True,
        )

    @staticmethod
    def _filename(result: TaskResult) -> str:
        identity = f"{result.task_id}\0{result.attempt_id}".encode()
        digest = hashlib.sha256(identity).hexdigest()[:12]
        task = re.sub(r"[^A-Za-z0-9_.-]+", "_", result.task_id).strip("._-")[:64] or "task"
        return f"{task}.{digest}.json"


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _old_file_stat(path: Path, cutoff: float) -> os.stat_result | None:
    info = path.stat(follow_symlinks=False)
    return info if stat.S_ISREG(info.st_mode) and info.st_mtime < cutoff else None


def _file_stamp(info: os.stat_result) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size)


@contextmanager
def _legacy_lock(path: Path) -> Iterator[bool]:
    stripe = hashlib.sha256(path.stem.encode()).hexdigest()[0]
    anchor = path.parent / f".lock-{stripe}"
    # v2 waiters never recheck the inode. Keep the bounded sixteen stripe anchors stable.
    fd = os.open(anchor, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def _clock_identity() -> str | None:
    """Monotonic timestamps are comparable only within the same boot and time namespace."""
    try:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        namespace = os.readlink("/proc/self/ns/time")
    except OSError:
        return None
    return f"{boot}:{namespace}" if boot else None


__all__ = ["OutboxDrain", "OutboxEntry", "ResultOutbox"]
