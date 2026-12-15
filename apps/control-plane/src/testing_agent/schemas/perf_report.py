from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class ReportModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class ReportStep(ReportModel):
    step_id: str
    scenario: str
    name: str
    method: str
    path_template: str
    values: dict[str, float | None]


class Criterion(ReportModel):
    metric: str
    expression: str
    passed: bool | None
    actual: float | None


class Report(ReportModel):
    run_id: str
    started_at: datetime | None
    finished_at: datetime | None
    archive_status: str
    archive_error: str
    steps: list[ReportStep]
    criteria: list[Criterion]
    confirmed: bool
    load: str
    live: dict[str, float] = Field(default_factory=dict)
    live_error: str = ""
    as_of: datetime | None = None


class Trend(ReportModel):
    metric: str
    step_id: str = ""
    scenario: str = ""
    unit: str
    points: list[tuple[int, float | None]]


class Metrics(ReportModel):
    run_id: str
    start: int = Field(serialization_alias="from")
    to: int
    source: str = "none"
    quality: str = "pending"
    resolution_sec: int = 1
    warnings: list[str] = Field(default_factory=list)
    series: list[Trend] = Field(default_factory=list)
    totals: dict[str, float] = Field(default_factory=dict)
