"""Model output for the two capture phases and shared wire versions."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel

INPUT_VERSION = "api_interface_match_input/1.0"
RESULT_VERSION = "api_interface_match_result/1.0"
CAPTURE_MODE = "interface_capture"
MATCH_CAPABILITY = "api_interface_match/1.0"
CONTEXT_VERSION = "api_match_context/1.0"
ASSESSMENT_BATCH_SIZE = 8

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
    quote: Annotated[str, StringConstraints(min_length=1, max_length=800)]


class Reference(MatchModel):
    kind: Literal["interface_id", "method_path"]
    interface_id: Id | None = None
    method: Id | None = None
    path: Text | None = None
    software_repository_id: Id | None = None
    evidence_id: Id


class MaterialPoint(MatchModel):
    action_id: Id
    verb: Id
    object: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    evidence_ids: list[Id] = Field(min_length=1, max_length=8)
    references: list[Reference] = Field(default_factory=list, max_length=8)


class Assessment(MatchModel):
    candidate_ref: InterfaceRef
    evidence_ids: list[Id] = Field(min_length=1, max_length=8)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]


class ActionMatch(MatchModel):
    action_id: Id
    assessments: list[Assessment] = Field(min_length=1, max_length=20)


class MaterialAnalysis(MatchModel):
    evidence: list[Evidence] = Field(max_length=450)
    points: list[MaterialPoint] = Field(max_length=100)


class CandidateAnalysis(MatchModel):
    action_matches: list[ActionMatch] = Field(max_length=ASSESSMENT_BATCH_SIZE)
