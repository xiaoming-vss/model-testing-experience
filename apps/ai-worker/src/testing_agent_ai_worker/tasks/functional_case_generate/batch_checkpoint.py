"""Task journals and integrity-checked storage for failed preparation snapshots."""

import fcntl
import hashlib
import json
import os
import tempfile
from collections import Counter
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import UUID, uuid4

from testing_agent_ai_worker.tasks.retention import active_batches


def digest(value: object) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def skill_digest(directory: Path) -> str:
    """Bind recovery to the installed task skills, including reference files."""
    files = {}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            raise ValueError("功能用例技能目录不能使用符号链接")
        if path.is_file():
            files[path.relative_to(directory).as_posix()] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return digest(files)


class BatchCheckpoint:
    """A new execution may read previous successes, never its own concurrent votes."""

    def __init__(self, root: Path, identity: object):
        self.root = root / digest(identity)
        if self.root.is_symlink():
            raise ValueError("批次目录不能使用符号链接")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.positions: Counter[str] = Counter()
        self.fallback: dict[str, str] = {}
        self.prepared: dict[str, str] | None = None
        self.reused = 0
        self.hits = 0
        self.restart()

    def restart(self) -> None:
        """Start another pass only after every producer of this attempt has stopped."""
        self.previous = {f.stem for f in self.root.glob("*.json")}
        self.positions.clear()
        self.preparing = True
        if self.prepared is not None:
            self.prepared.clear()

    @property
    def preparing_generation(self) -> bool:
        return self.preparing and self.prepared is not None

    def remember(self, key: str, value: str) -> None:
        if self.preparing and self.prepared is not None:
            self.prepared[key] = value

    def reserve(self, key: object) -> str:
        sig = digest(key)
        self.positions[sig] += 1
        return f"{sig}-{self.positions[sig]}"

    def read(self, key: str) -> str | None:
        if key not in self.previous:
            return None
        try:
            path = self.root / (key + ".json")
            if path.is_symlink():
                return None
            entry = json.loads(path.read_text(encoding="utf-8"))
            value = entry["value"]
            if isinstance(value, str) and entry["digest"] == digest([key, value]):
                return value
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            pass
        return None

    def write(self, key: str, value: str) -> None:
        tmp = tempfile.NamedTemporaryFile(mode="w", dir=self.root, encoding="utf-8", delete=False)
        try:
            with tmp:
                json.dump(dict(digest=digest([key, value]), value=value), tmp, ensure_ascii=False)
            os.replace(tmp.name, self.root / (key + ".json"))
        finally:
            Path(tmp.name).unlink(missing_ok=True)

    def case_id(self, case: dict) -> str:
        key = self.reserve(["case-id", case])
        old = self.read(key)
        if old:
            try:
                if UUID(old).version == 4:
                    return old
            except ValueError:
                pass
        value = str(uuid4())
        self.write(key, value)
        return value


@contextmanager
def active_checkpoint(workspace: Path, identity: object) -> Iterator[BatchCheckpoint]:
    # Protect creation until the exact batch lock takes over from the workspace lock.
    with ExitStack() as stack:
        with active_batches(workspace) as root:
            checkpoint = BatchCheckpoint(root, identity)
            fd = os.open(checkpoint.root, os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_SH)
        yield checkpoint
