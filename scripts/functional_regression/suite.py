"""Immutable sample manifest and validation for the local functional regression suite."""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "docs/ai-worker/records/2026-12-15-functional-regression.json"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_suite(inputs: Path) -> dict:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for key, spec in manifest["samples"].items():
        folder = inputs / key
        for name, field in (("input", "sha256"), ("reference", "referenceSha256")):
            if sha((folder / f"{name}.json").read_bytes()) != spec[field]:
                raise ValueError(f"{key}/{name} 与基准摘要不一致")
        refs = json.loads((folder / "reference.json").read_text(encoding="utf-8"))
        ids = {p["id"] for p in refs["points"]["testPoints"]}
        if len(ids) != spec["points"] or not set(spec["focus"]) <= ids:
            raise ValueError(f"{key} 的基准测试点不完整")
    return manifest


def resume_from(folder: Path, spec: dict) -> str | None:
    """Resume only a terminated trial and verify each completed stage."""
    events = [json.loads(s) for s in (folder / "events.jsonl").read_text().splitlines()]
    if not events or events[-1]["event"] not in {"failure", "complete"}:
        raise ValueError(f"{folder.name} is not a terminated trial")
    if any(e["source"] != spec["sha256"] for e in events if e["event"] == "begin"):
        raise ValueError("Trial input mismatch")
    for stage in ("case_names", "detailed_cases"):
        path = folder / (stage + ".json")
        saved = [
            e["digest"]
            for e in events
            if e["event"] == "complete" and e["stage"] == stage
        ]
        if not saved:
            if (
                path.exists()
                or events[-1]["event"] != "failure"
                or events[-1]["stage"] != stage
            ):
                raise ValueError("Inconsistent stage checkpoint")
            return stage
        if saved != [sha(path.read_bytes())]:
            raise ValueError("Completed artifact changed")
    return None
