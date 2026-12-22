"""Coordinate Pi RPC session use with the worker's maintenance thread."""

import logging
import os
import re
import shutil
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

_LOCK = Lock()
_ACTIVE: Counter[Path] = Counter()
LOGGER = logging.getLogger(__name__)


@contextmanager
def active_session(path: Path) -> Iterator[None]:
    with _LOCK:
        _ACTIVE[path] += 1
    try:
        yield
    finally:
        with _LOCK:
            # A resumed session may have been read without Pi appending a turn.
            try:
                os.utime(path, follow_symlinks=False)
            except FileNotFoundError:
                pass
            except OSError as exc:
                LOGGER.warning("session timestamp update failed: error_type=%s", type(exc).__name__)
            _ACTIVE[path] -= 1
            if not _ACTIVE[path]:
                del _ACTIVE[path]


def sweep_sessions(directory: Path, cutoff: float) -> None:
    if not directory.is_dir() or directory.resolve() != directory:
        return
    for path in directory.iterdir():
        if not re.fullmatch(r"[0-9a-f]{64}(?:\.jsonl)?", path.name):
            continue
        try:
            with _LOCK:
                if path in _ACTIVE or path.is_symlink() or path.stat().st_mtime > cutoff:
                    continue
                if path.is_file():
                    path.unlink()
                elif path.is_dir() and all(
                    item.lstat().st_mtime <= cutoff for item in path.rglob("*")
                ):
                    shutil.rmtree(path)
        except FileNotFoundError:
            continue
        except OSError as exc:
            LOGGER.warning("session cleanup failed: error_type=%s", type(exc).__name__)
