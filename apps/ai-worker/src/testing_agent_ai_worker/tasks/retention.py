"""Private temporary work and bounded retention for failed model calls."""

from __future__ import annotations

import fcntl
import json
import logging
import os
import re
import shutil
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

RETENTION_HOURS = 24
MAX_RETAINED_RUNS = 128
MAX_RETAINED_BYTES = 64 * 1024 * 1024
MAX_DIAGNOSTIC_BYTES = 256 * 1024
LOGGER = logging.getLogger(__name__)


def private_directory(directory: Path, workspace: Path) -> Path:
    expected = directory.absolute()
    if expected.resolve() != expected or not expected.is_relative_to(workspace):
        raise ValueError("产物输出目录必须位于当前任务工作区内，且不能使用重定向目录")
    expected.mkdir(parents=True, exist_ok=True, mode=0o700)
    return expected


def retain_failed_workspace(run_root: Path, retention_hours: float) -> None:
    if not run_root.is_dir() or run_root.resolve() != run_root.absolute():
        return
    until = datetime.now(UTC) + timedelta(hours=retention_hours)
    marker = tempfile.NamedTemporaryFile(dir=run_root, mode="w", encoding="utf-8", delete=False)
    try:
        with marker:
            marker.write(until.isoformat())
        os.replace(marker.name, run_root / ".retain-until")
    finally:
        Path(marker.name).unlink(missing_ok=True)
    (run_root / ".active").unlink(missing_ok=True)


@contextmanager
def temporary_workspace(directory: Path, workspace: Path) -> Iterator[Path]:
    directory = private_directory(directory, workspace)
    _mark_active(directory)
    try:
        yield directory
    finally:
        if directory.resolve() == directory:
            shutil.rmtree(directory, ignore_errors=True)


@contextmanager
def diagnostic_run(
    directory: Path, workspace: Path, *, retain: Callable[[], bool] | None = None
) -> Iterator[Path]:
    directory = private_directory(directory, workspace)
    _mark_active(directory)
    try:
        yield directory
    except BaseException:
        _finish_diagnostics(directory, retain=True)
        raise
    else:
        _finish_diagnostics(
            private_directory(directory, workspace), retain=retain is not None and retain()
        )


def _finish_diagnostics(directory: Path, *, retain: bool) -> None:
    if directory.resolve() != directory:
        return
    kept = 0
    if retain:
        # Retain bounded Worker logs only. The model may have left arbitrarily large files.
        for item in directory.iterdir():
            if (
                item.name in {"attempt-0.json", "attempt-1.json", "attempt-2.json"}
                and not item.is_symlink()
                and item.is_file()
                and item.stat().st_size <= MAX_DIAGNOSTIC_BYTES
            ):
                kept += 1
            elif item.is_dir() and not item.is_symlink():
                shutil.rmtree(item, ignore_errors=True)
            else:
                item.unlink(missing_ok=True)
    if kept:
        retain_failed_workspace(directory, RETENTION_HOURS)
    else:
        shutil.rmtree(directory, ignore_errors=True)


def write_diagnostic(
    directory: Path, workspace: Path, attempt: int, payload: dict[str, Any]
) -> None:
    directory = private_directory(directory, workspace)
    raw = payload.get("rawResponse")
    oversized = isinstance(raw, str) and len(raw) > MAX_DIAGNOSTIC_BYTES
    data = (
        ""
        if oversized
        else json.dumps(payload, ensure_ascii=True, default=lambda value: type(value).__name__)
    )
    if oversized or len(data) > MAX_DIAGNOSTIC_BYTES:
        data = json.dumps(
            {
                "stage": payload["stage"],
                "attempt": attempt,
                "code": payload["code"],
                "error": payload["error"][:1000],
                "rawResponse": raw[:8000] if isinstance(raw, str) else None,
                "diagnosticTruncated": True,
            },
            ensure_ascii=True,
        )
    target = directory / f"attempt-{attempt}.json"
    try:
        fd = os.open(
            target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600
        )
    except FileExistsError:
        raise ValueError("产物诊断文件已存在或使用了符号链接") from None
    with os.fdopen(fd, "w", encoding="utf-8") as output:
        output.write(data)


def _mark_active(directory: Path) -> None:
    with (directory / ".active").open("x", encoding="utf-8") as marker:
        marker.write(str(os.getpid()))


def _remove_artifact(path: Path) -> None:
    try:
        if not path.is_symlink() and path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
    except FileNotFoundError:
        pass
    except OSError as exc:
        LOGGER.warning("artifact removal failed: error_type=%s", type(exc).__name__)


@contextmanager
def active_batches(workspace: Path) -> Iterator[Path]:
    """Share the task directory lock across executions, excluding cache removal."""
    workspace = private_directory(workspace, workspace)
    fd = os.open(workspace, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH)
        yield private_directory(workspace / "functional-batches", workspace)
    finally:
        os.close(fd)


def cleanup_delivered_batch(completed: Path | None) -> None:
    if completed is None:
        return
    try:
        remove_batches(completed.parent.parent, completed=completed)
    except OSError as exc:
        LOGGER.warning("delivered batch cleanup failed: error_type=%s", type(exc).__name__)


def remove_batches(workspace: Path, *, completed: Path | None = None, cutoff: float = 0) -> None:
    """Skip live tasks and only remove our own completed or expired batch directories."""
    root = workspace / "functional-batches"
    try:
        if not root.is_dir() or root.resolve() != root:
            return
        fd = os.open(workspace, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            for path in root.iterdir():
                if (
                    not re.fullmatch(r"[0-9a-f]{64}", path.name)
                    or path.is_symlink()
                    or not path.is_dir()
                ):
                    continue
                if path == completed or (completed is None and _abandoned(path, cutoff)):
                    batch_fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
                    try:
                        fcntl.flock(batch_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        _remove_artifact(path)
                    except BlockingIOError:
                        continue
                    finally:
                        os.close(batch_fd)
            if not any(root.iterdir()):
                root.rmdir()
        finally:
            os.close(fd)
    except (BlockingIOError, FileNotFoundError):
        pass
    except OSError as exc:
        LOGGER.warning("batch cleanup failed: error_type=%s", type(exc).__name__)


def sweep_model_artifacts(workspaces: Path, now: datetime) -> None:
    """Apply age and global count/byte limits to diagnostics and old module workspaces."""
    retained: list[tuple[datetime, int, Path]] = []
    cutoff = now.timestamp() - RETENTION_HOURS * 3600
    for project in workspaces.glob("project-*"):
        if project.is_dir() and project.resolve() == project:
            remove_batches(project, cutoff=cutoff)
    for task in workspaces.glob("project-*/task-*"):
        if task.is_symlink() or task.resolve() != task:
            continue
        remove_batches(task, cutoff=cutoff)
        diagnostics = task / "diagnostics"
        modules = task / "module-runs"
        if diagnostics.is_symlink() or modules.is_symlink():
            continue
        # Recognize the older, unmarked call/dispatch directories after the same age limit.
        for directory in modules.glob("*"):
            if _abandoned(directory, cutoff):
                _remove_artifact(directory)
        for marker in diagnostics.rglob(".retain-until"):
            directory = marker.parent
            if marker.is_symlink() or directory.resolve() != directory:
                continue
            try:
                expires = datetime.fromisoformat(marker.read_text(encoding="utf-8"))
                size = sum(
                    item.stat().st_size
                    for item in directory.iterdir()
                    if item.is_file() and not item.is_symlink()
                )
                if expires.tzinfo is None:
                    expires = expires.replace(tzinfo=UTC)
            except (OSError, ValueError):
                continue
            if expires <= now:
                _remove_artifact(directory)
            else:
                retained.append((expires, size, directory))
        # Older UI releases left successful surface copies and unmarked advisory review logs.
        for path in diagnostics.glob("ui_surface/*/artifact.json"):
            if path.resolve() == path and path.is_file():
                _remove_artifact(path)
        for path in diagnostics.glob("ui_yaml/*/missing-review/attempt-*.json"):
            if path.resolve() != path or (path.parent / ".retain-until").exists():
                continue
            try:
                info = path.stat()
                expires = datetime.fromtimestamp(info.st_mtime, UTC) + timedelta(
                    hours=RETENTION_HOURS
                )
                if expires <= now or info.st_size > MAX_DIAGNOSTIC_BYTES:
                    _remove_artifact(path)
                else:
                    retained.append((expires, info.st_size, path))
            except OSError:
                continue
        candidates = {path.parent for path in diagnostics.rglob("attempt-*.json")}
        candidates.update(path.parent for path in diagnostics.rglob(".active"))
        for directory in candidates:
            if not (directory / ".retain-until").exists() and _abandoned(directory, cutoff):
                _remove_artifact(directory)
        for directory in reversed(sorted(diagnostics.rglob("*"))):
            try:
                if directory.is_dir() and directory.stat().st_mtime <= cutoff:
                    directory.rmdir()
            except OSError:
                pass

    size = 0
    for index, (_, count, target) in enumerate(sorted(retained, reverse=True)):
        size += count
        if index >= MAX_RETAINED_RUNS or size > MAX_RETAINED_BYTES:
            _remove_artifact(target)


def _abandoned(directory: Path, cutoff: float) -> bool:
    try:
        if (
            not directory.is_dir()
            or directory.resolve() != directory
            or directory.stat().st_mtime > cutoff
        ):
            return False
        active = directory / ".active"
        if active.is_file() and not active.is_symlink():
            pid = int(active.read_text(encoding="utf-8"))
            if pid > 0:
                os.kill(pid, 0)
                return False
    except ProcessLookupError:
        return True
    except (OSError, ValueError):
        return False
    return True
