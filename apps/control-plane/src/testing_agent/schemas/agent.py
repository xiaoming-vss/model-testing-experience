from datetime import datetime
from typing import Annotated, Literal, get_args

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

from testing_agent.core.utc import as_utc
from testing_agent.schemas.common import StrictRequest

Operation = Literal[
    "project:read",
    "sprint:create",
    "requirement:create",
    "sprint:read",
    "requirement:read",
    "case:read",
    "generation:read",
    "candidate:read",
    "generation:run",
    "generation:cancel",
    "generation:external",
    "generation:self-check",
]
Key = Annotated[str, Field(min_length=1, max_length=64)]
Name = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f\x7f]+$")]


class Input(StrictRequest):
    model_config = ConfigDict(alias_generator=to_camel)


class Pair(Input):
    project_id: Key
    operation: Operation


class Device(Input):
    client_name: Name
    operations: list[Operation] = Field(min_length=1, max_length=len(get_args(Operation)))

    @field_validator("operations")
    @classmethod
    def unique(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("duplicate operation")
        return value


class Inspect(Input):
    user_code: Key


class Exchange(Input):
    device_code: Key


class Selection(Input):
    pairs: list[Pair] = Field(min_length=1, max_length=100)
    expires_at: AwareDatetime

    @field_validator("pairs")
    @classmethod
    def unique(cls, value):
        if len({(p.project_id, p.operation) for p in value}) != len(value):
            raise ValueError("duplicate grant")
        return value


class Approve(Selection):
    request_id: Key
    decision: Literal["approve"]


class Deny(Input):
    request_id: Key
    decision: Literal["deny"]


class Pat(Selection):
    name: Name


class DTO(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class Profile(DTO):
    user_id: str
    name: str


class ProjectItem(DTO):
    project_id: str
    name: str


class SprintItem(ProjectItem):
    sprint_id: str
    status: Literal["planned", "running", "completed"]


class Timestamped(DTO):
    updated_at: datetime | None

    @field_validator("updated_at", "invalidated_at", mode="before", check_fields=False)
    @classmethod
    def normalize(cls, value):
        return value or None

    @field_validator("updated_at", "invalidated_at", check_fields=False)
    @classmethod
    def utc(cls, value):
        return as_utc(value)


class RequirementItem(Timestamped):
    requirement_id: str
    sprint_id: str
    name: str
    document_type: str


class RequirementDetail(RequirementItem):
    document_hash: str
    document_content: str


class CaseBase(Timestamped):
    case_id: str
    suite_id: str
    title: str
    priority: str
    invalidated_at: datetime | None


class CaseItem(CaseBase):
    requirement_id: str


class CaseDetail(CaseBase):
    module: str
    preconditions: str
    steps: str
    expected_results: str


class DeviceStarted(DTO):
    device_code: str
    user_code: str
    verification_uri: str
    expires_in: int
    interval: int


class DeviceInfo(DTO):
    request_id: str
    client_name: str
    operations: list[Operation]
    expires_at: datetime


class Decision(DTO):
    state: Literal["approved", "denied"]


class Pending(DTO):
    state: Literal["pending", "slow_down"]
    interval: int


class Issued(DTO):
    state: Literal["issued"]
    access_token: str
    grant_id: str
    expires_at: datetime


class PatIssued(DTO):
    grant_id: str
    pat: str
    expires_at: datetime


class Revoked(DTO):
    revoked_at: datetime


class EffectivePair(DTO):
    project_id: str
    operation: Operation
    effective: bool


class GrantInfo(DTO):
    grant_id: str
    name: str
    kind: Literal["device", "pat"]
    active: bool
    pairs: list[EffectivePair]
    expires_at: datetime
    revoked_at: datetime | None
    last_used_at: datetime | None


class Grants(DTO):
    supported_operations: list[Operation] = Field(default_factory=lambda: list(get_args(Operation)))
    items: list[GrantInfo]
    has_more: bool
    enabled: bool


class Event(DTO):
    event_id: str
    grant_id: str | None
    operation: str
    outcome: int
    created_at: datetime


class History(DTO):
    items: list[Event]
    has_more: bool
