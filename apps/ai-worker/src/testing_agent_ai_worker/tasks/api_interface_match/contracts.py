"""Model result shapes aligned with control-plane ADR 0048."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel

from testing_agent_ai_worker.skill_names import API_CAPTURE_SKILL, API_MATCH_SKILL

INPUT_VERSION = "api_interface_match_input/1.0"
RESULT_VERSION = "api_interface_match_result/1.0"
MATCH_CAPABILITY = "api_interface_match/1.0"
CAPTURE_CAPABILITY = "api_interface_capture/1.0"
CAPTURE_MODE = "interface_capture"
CONTEXT_VERSION = "api_match_context/1.0"


def match_skill(frozen: dict) -> str:
    if frozen.get("matchMode") == CAPTURE_MODE and frozen.get("skillName") == API_CAPTURE_SKILL:
        return API_CAPTURE_SKILL
    return API_MATCH_SKILL


Id = Annotated[str, StringConstraints(min_length=1, max_length=128)]
Text = Annotated[str, StringConstraints(min_length=1, max_length=4000)]


class MatchModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, extra="forbid", strict=True)


class InterfaceRef(MatchModel):
    interface_id: Id
    record_version: int = Field(ge=1, strict=True)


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


class MaterialAnalysis(MatchModel):
    evidence: list[Evidence] = Field(max_length=450)
    scenarios: list[Scenario] = Field(max_length=100)
    coverage_gaps: list[Gap] = Field(default_factory=list, max_length=150)


class CandidateAnalysis(MatchModel):
    action_matches: list[ActionMatch] = Field(max_length=150)


class MatchOutput(MaterialAnalysis, CandidateAnalysis):
    schema_version: Literal["api_interface_match_result/1.0"]
    skill_revision: Id
