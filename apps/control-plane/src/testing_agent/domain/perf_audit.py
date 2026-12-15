"""Reconcile an immutable model review with the current candidate and live readiness."""

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from testing_agent.domain.perf_contract import STAGES


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    index: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=400)


class _Issue(_Record):
    kind: Literal["fix", "prepare", "human", "upstream"]
    action: str = Field(min_length=1, max_length=500)


class _Change(_Record):
    path: str = Field(max_length=250)
    before: str = Field(max_length=500)
    after: str = Field(max_length=500)


class _Report(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    digest: str
    count: int
    status: Literal["verified", "incomplete"]
    changes: list[_Change]
    remaining: list[_Issue]
    initial: list[_Issue]


def assessment(
    stage: str, value: dict[str, Any], rules: dict[str, Any], report: object
) -> dict[str, Any]:
    rows = value[STAGES[stage][1]]
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    audit: _Report | None
    try:
        audit = _Report.model_validate(report)
        if (
            audit.digest != hashlib.sha256(raw.encode()).hexdigest()
            or audit.count != len(rows)
            or any(x.index > len(rows) for x in (*audit.changes, *audit.initial, *audit.remaining))
        ):
            audit = None
    except ValidationError:
        audit = None
    status = audit.status if audit else "unreviewed"
    items = []
    for i, row in enumerate(rows, 1):
        key = row.get("planId", row.get("id"))
        notes = [x.model_dump() for x in audit.remaining if x.index == i] if audit else []
        for field, kind in (("decisions", "human"), ("preparation", "prepare")):
            for issue in rules[field]:
                if issue["id"] == key:
                    notes.append(dict(index=i, kind=kind, reason=issue["reason"], action=""))
        changes = [x.model_dump() for x in audit.changes if x.index == i] if audit else []
        decision = any(n["kind"] != "prepare" for n in notes)
        state = (
            "human"
            if decision
            else ("unreviewed" if status != "verified" else "fixed" if changes else "pass")
        )
        items.append(
            {"name": row["name"], "id": key, "state": state, "issues": notes, "changes": changes}
        )
    return {
        "status": status,
        "items": items,
        "initial": [x.model_dump() for x in audit.initial] if audit else [],
    }
