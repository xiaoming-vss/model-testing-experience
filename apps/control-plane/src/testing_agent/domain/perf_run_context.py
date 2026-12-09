from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class PerfRunContext:
    """Common metadata and authorized inputs captured once for a run or suite."""

    user_id: str
    project_id: str
    sprint_id: str | None
    sprint_name: str
    environment_id: str
    environment_name: str
    monitoring_snapshot: dict[str, Any]
    environment: dict[str, Any] = field(repr=False)
    remote_write: dict[str, Any] = field(repr=False)
    secret_variables: frozenset[str] = field(repr=False)
    secrets: tuple[str, ...] = field(repr=False)
