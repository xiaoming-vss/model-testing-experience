from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

Domain = Literal["ai", "api", "ui", "integration", "perf"]
Label = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")]


class Wire(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class NodeUpdate(Wire):
    domain: Domain
    worker_id: str = Field(min_length=1, max_length=128)
    labels: list[Label] = Field(max_length=16)
    draining: bool


class NodeView(NodeUpdate):
    last_seen_at: datetime
    capabilities: list[str]
    active: int
    online: bool


class Policy(Wire):
    project_id: str = Field(min_length=1, max_length=64)
    domain: Domain
    required_label: Label | Literal[""]
    max_active: int = Field(ge=0, le=10000, strict=True)


class QueueView(Wire):
    domain: Domain
    pending: int = 0
    active: int = 0
    unknown: int = 0
    oldest_seconds: int = 0


class TaskView(Wire):
    domain: Domain
    project_id: str | None
    task_id: str
    task_type: str
    status: str
    worker_id: str
    created_at: datetime
    trace_id: str | None


class RuntimeView(Wire):
    tasks: list[TaskView]
    queues: list[QueueView]
    nodes: list[NodeView]
    policies: list[Policy]
    projects: dict[str, str]


class TableSize(Wire):
    name: str
    rows: int
    bytes: int


class DatabaseView(Wire):
    total: int
    errors: int
    slow: int
    samples: int
    p95: float
    p99: float
    checkedout: int | None
    size: int | None
    overflow: int | None
    locks: dict[str, int]
    tables: list[TableSize]
