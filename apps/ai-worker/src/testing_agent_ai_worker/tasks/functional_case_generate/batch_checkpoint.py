"""Task-local recovery of validated functional batches. Never share across trials."""

import hashlib
import json
import os
import tempfile
from collections import Counter
from pathlib import Path
from uuid import UUID, uuid4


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
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.previous = {f.stem for f in self.root.glob("*.json")}
        self.positions: Counter[str] = Counter()
        self.hits = 0

    def reserve(self, key: object) -> str:
        sig = digest(key)
        self.positions[sig] += 1
        return f"{sig}-{self.positions[sig]}"

    def read(self, key: str) -> str | None:
        if key not in self.previous:
            return None
        try:
            entry = json.loads((self.root / (key + ".json")).read_text(encoding="utf-8"))
            value = entry["value"]
            if isinstance(value, str) and entry["digest"] == digest([key, value]):
                return value
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def write(self, key: str, value: str) -> None:
        with tempfile.NamedTemporaryFile(
            mode="w", dir=self.root, encoding="utf-8", delete=False
        ) as tmp:
            json.dump(dict(digest=digest([key, value]), value=value), tmp, ensure_ascii=False)
        os.replace(tmp.name, self.root / (key + ".json"))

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
