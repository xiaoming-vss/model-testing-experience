"""Model output for the two capture phases and shared wire versions."""

from typing import Annotated

from pydantic import Field, StringConstraints

from testing_agent_ai_worker.tasks.api_interface_match.contracts import (
    Id,
    InterfaceRef,
    MatchModel,
    Reference,
)

ASSESSMENT_BATCH_SIZE = 8


class Evidence(MatchModel):
    evidence_id: Id
    source_block_id: Id
    quote: Annotated[str, StringConstraints(min_length=1, max_length=800)]


class MaterialPoint(MatchModel):
    action_id: Id
    verb: Id
    object: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    evidence_ids: list[Id] = Field(min_length=1, max_length=8)
    references: list[Reference] = Field(max_length=8)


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
