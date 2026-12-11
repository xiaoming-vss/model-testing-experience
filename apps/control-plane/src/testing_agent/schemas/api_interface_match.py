"""Versioned browser commands and match Worker output."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import ConfigDict, Field, JsonValue, StringConstraints
from pydantic.alias_generators import to_camel

from testing_agent.schemas.common import StrictRequest

Id = Annotated[str, StringConstraints(min_length=1, max_length=128)]
Text = Annotated[str, StringConstraints(min_length=1, max_length=4000)]


class MatchModel(StrictRequest):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class MatchCommand(MatchModel):
    request_id: UUID


class StartMatch(MatchCommand):
    connection_id: Id


class InterfaceRef(MatchModel):
    interface_id: Id
    record_version: int = Field(ge=1, strict=True)


class RetryExtraction(StartMatch):
    failed_attempt_id: Id


class Evidence(MatchModel):
    evidence_id: Id
    source_block_id: Id
    locator: Text | None = None
    quote: Text


class Reference(MatchModel):
    kind: Literal["interface_id", "method_path"]
    interface_id: Id | None = None
    method: Id | None = None
    path: Text | None = None
    software_repository_id: Id | None = None
    evidence_id: Id


class Constraint(MatchModel):
    constraint_id: Id
    text: Text
    basis_status: Literal["explicit", "inferred", "needs_confirmation"]
    source_block_ids: list[Id] = Field(min_length=1, max_length=30)
    verification_mode: Literal["runtime_state", "external_fact"] | None = None


class StateTransition(MatchModel):
    from_: Text | None = Field(default=None, alias="from")
    to: Text | None = None
    evidence_ids: list[Id] = Field(default_factory=list, max_length=30)


class Action(MatchModel):
    action_id: Id
    order: int = Field(ge=1, strict=True)
    verb: Text
    object: Text
    required: bool = Field(strict=True)
    source_block_ids: list[Id] = Field(min_length=1, max_length=30)
    preconditions: list[Constraint] = Field(default_factory=list, max_length=25)
    references: list[Reference] = Field(default_factory=list, max_length=20)
    state_transition: StateTransition | None = None


class Binding(MatchModel):
    from_pointer: Text | None = None
    to_pointer: Text | None = None
    value_name: Text | None = None


class Dependency(MatchModel):
    from_action_id: Id
    to_action_id: Id
    kind: Literal["sequence", "state", "data"]
    source_block_ids: list[Id] = Field(min_length=1, max_length=30)
    binding: Binding | None = None
    constraint_id: Id | None = None


class Gap(MatchModel):
    code: Id
    scenario_id: Id
    action_id: Id | None = None
    constraint_id: Id | None = None
    evidence_ids: list[Id] = Field(default_factory=list, max_length=30)
    detail: Text


class Scenario(MatchModel):
    scenario_id: Id
    title: Text
    source_block_ids: list[Id] = Field(min_length=1, max_length=30)
    actions: list[Action] = Field(min_length=1, max_length=150)
    dependencies: list[Dependency] = Field(default_factory=list, max_length=150)
    unresolved: list[Gap] = Field(default_factory=list, max_length=50)


class Difference(MatchModel):
    dimension: Id
    judgment: Literal["supports", "matches", "conflicts", "unknown"]
    note: Text
    field_path: Text | None = None


class Assessment(MatchModel):
    candidate_ref: InterfaceRef
    fit: Literal["direct", "semantic", "possible", "conflict"]
    evidence_ids: list[Id] = Field(default_factory=list, max_length=30)
    differences: list[Difference] = Field(default_factory=list, max_length=30)


class ActionMatch(MatchModel):
    action_id: Id
    assessments: list[Assessment] = Field(max_length=20)
    unresolved: list[Gap] = Field(default_factory=list, max_length=50)


class MatchOutput(MatchModel):
    schema_version: Literal["api_interface_match_result/1.0"]
    match_mode: Literal["interface_capture"] | None = None
    skill_revision: Id
    evidence: list[Evidence] = Field(max_length=450)
    scenarios: list[Scenario] = Field(max_length=100)
    action_matches: list[ActionMatch] = Field(max_length=150)
    coverage_gaps: list[Gap] = Field(default_factory=list, max_length=150)


class MatchConfirmationReceipt(MatchModel):
    confirmation_id: Id
    requirement_id: Id | None = Field(default=None, exclude_if=lambda value: value is None)
    request_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    run_id: Id | None = Field(default=None, exclude_if=lambda value: value is None)
    candidate_id: Id | None = Field(default=None, exclude_if=lambda value: value is None)
    match_current_token: Id | None = Field(default=None, exclude_if=lambda value: value is None)
    extraction_attempt_id: Id
    status: Literal["extract_queued"]
    replayed: bool


class MatchExtractionAttemptView(MatchModel):
    attempt_id: Id
    status: Literal["pending", "claimed", "running", "success", "failed", "canceled", "error"]
    candidate_id: Id | None
    confirmation_id: Id | None
    error_message: str
    interface_config_ref: dict[str, JsonValue] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class MatchRunRead(MatchModel):
    run: dict[str, JsonValue] | None
