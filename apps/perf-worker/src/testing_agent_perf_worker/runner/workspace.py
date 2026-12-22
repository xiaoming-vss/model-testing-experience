"""Per-run workspace management."""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from ..core.io import mkdir_secure, write_secure_text

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass(frozen=True)
class Workspace:
    root: Path
    log_path: Path
    summary_path: Path
    result_path: Path
    inputs_dir: Path

    @classmethod
    def create(cls, workspace_root: Path, run_id: str) -> Workspace:
        mkdir_secure(workspace_root)
        root = Path(tempfile.mkdtemp(prefix=f"{_safe_name(run_id)}-", dir=workspace_root))
        inputs_dir = root / "inputs"
        mkdir_secure(inputs_dir)
        return cls(
            root=root,
            log_path=root / "k6.log",
            summary_path=root / "summary.json",
            result_path=root / "result.json",
            inputs_dir=inputs_dir,
        )

    def write_result(self, text: str) -> None:
        (self.root / ".confirmed").unlink(missing_ok=True)
        write_secure_text(self.result_path, text, overwrite=True)

    def confirm(self, reported_text: str) -> None:
        """Only a successful completion response authorizes eventual removal."""
        try:
            write_secure_text(
                self.root / ".confirmed", hashlib.sha256(reported_text.encode()).hexdigest()
            )
        except OSError as error:
            logging.getLogger(__name__).warning(
                "Confirmation marker failed error=%s", type(error).__name__
            )

    def secure_summary(self) -> None:
        """k6 writes summary.json itself; tighten it to the workspace policy."""

        try:
            self.summary_path.chmod(0o600)
        except FileNotFoundError:
            return


def _safe_name(run_id: str) -> str:
    name = _SAFE_NAME_RE.sub("_", run_id).strip("._")
    return name[:110] or "run"


_RETENTION_SECONDS = 7 * 86400


def cleanup_confirmed(workspace_root: Path) -> None:
    """Unmarked attempts (including active, offline and legacy runs) never expire."""
    cutoff = time.time() - _RETENTION_SECONDS
    try:
        for root in workspace_root.iterdir():
            try:
                if root.is_symlink() or not root.is_dir():
                    continue
                marker = root / ".confirmed"
                result = root / "result.json"
                if marker.is_symlink() or not marker.is_file() or marker.stat().st_mtime >= cutoff:
                    continue
                if result.is_symlink() or not result.is_file():
                    continue
                with result.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                if marker.read_bytes() == digest.encode():
                    shutil.rmtree(root)
            except OSError as error:
                logging.getLogger(__name__).warning(
                    "Workspace cleanup failed error=%s", type(error).__name__
                )
    except FileNotFoundError:
        return
    except OSError as error:
        logging.getLogger(__name__).warning("Workspace scan failed error=%s", type(error).__name__)
