from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator

from testing_agent.core.utc import as_utc
from testing_agent.schemas.agent import DTO, Input, Key
from testing_agent.schemas.generation_candidates import CandidateDisposition
from testing_agent.schemas.generation_chain import ChainStageState
from testing_agent.schemas.requirement_design import DesignKind


class Stage(DTO):
    kind: DesignKind
    stage: str
    label: str
    state: ChainStageState
    configured: bool
    required_stages: list[str]
    optional_stages: list[str]
    continuation_stage: str | None
    active_run_id: str | None


class Graph(DTO):
    requirement_id: str
    stages: list[Stage]


class Status(Stage):
    requirement_id: str
    current_candidate_id: str | None


class Summary(DTO):
    candidate_id: str
    snapshot_id: str
    generation_mode: Literal["trial", "current"]
    disposition: CandidateDisposition
    is_current: bool
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        return as_utc(value)


class Basis(DTO):
    chain_kind: str
    stage: str
    candidate_id: str
    snapshot_id: str
    direct: bool


class Detail(Summary):
    requirement_id: str
    kind: DesignKind
    stage: str
    format: str
    content: str
    basis_sources: list[Basis]


class ModelItem(DTO):
    connection_id: str
    name: str


class Run(Input):
    request_id: UUID
    connection_id: Key
    source_repository_id: Key | None = None


class Cancel(Input):
    pass


class Receipt(DTO):
    request_id: str
    attempt_id: str
    replayed: bool


class Progress(DTO):
    attempt_id: str
    requirement_id: str
    kind: DesignKind
    stage: str
    status: Literal["pending", "claimed", "running", "success", "failed", "error", "canceled"]
    completed_modules: int
    total_modules: int
    candidate_id: str | None
    failure_reason: str | None


class ExternalPacket(DTO):
    attempt_id: str
    requirement_id: str
    stage: str
    skill: str
    rules_hash: str
    instructions: str
    output_schema: str
    inputs: str


class ExternalSubmission(Input):
    attempt_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    content: str = Field(min_length=1, max_length=2097152)


class ExternalReceipt(DTO):
    attempt_id: str
    candidate_id: str
    replayed: bool


class PlanStep(DTO):
    kind: DesignKind
    stage: str
    action: Literal[
        "reuse",
        "inspect",
        "wait",
        "configure",
        "invalid",
        "failed",
        "generate",
        "blocked",
        "missing_document",
    ]
    current_candidate_id: str | None
    active_attempt_id: str | None
    available_count: int
    optional_stages: list[str]


class GoalPlan(DTO):
    requirement_id: str
    goal: str
    regenerate: bool
    next_stage: str | None
    steps: list[PlanStep]
