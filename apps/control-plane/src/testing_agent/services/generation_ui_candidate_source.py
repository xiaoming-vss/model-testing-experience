"""Read the frozen source and preserved recordings for a retry."""

# transaction-bound: callers recheck selected candidate identity under parent locks.

from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.domain.generation_source_closure import SourceClosureError
from testing_agent.models.generation_candidates import (
    AiGenerationCandidate,
)
from testing_agent.repositories.generation_candidate_storage import candidate_stage_scope
from testing_agent.schemas.generation_candidates import (
    RecordedDispatch,
    UiRecordedRetryRequest,
)
from testing_agent.services.ui_generation_contracts import can_import_recording


@dataclass(frozen=True)
class RecordedRetrySource:
    candidate_id: str
    snapshot_id: str
    candidate_token: str
    source: dict[str, Any]


async def read_recorded_retry_source(
    session: AsyncSession, *, requirement_id: str, request: RecordedDispatch
) -> RecordedRetrySource:
    """Read a scoped server-owned source before verifying its complete ancestry.

    The caller must authorize the requirement. These values are provisional:
    dispatch must recheck the selected identity and validate the full candidate
    closure and formal-case root under locks after any remote GitLab calls.
    """
    if not isinstance(request.recorded, UiRecordedRetryRequest):
        raise SourceClosureError("source_conflict")
    scoped = await candidate_stage_scope(
        session, requirement_id=requirement_id, kind="ui", stage="ui_yaml"
    )
    if scoped is None:
        raise SourceClosureError("source_unknown")
    previous = await session.scalar(
        select(AiGenerationCandidate)
        .where(
            AiGenerationCandidate.chain_id == scoped[0],
            AiGenerationCandidate.stage_id == scoped[1],
            AiGenerationCandidate.candidate_id == request.retry_candidate_id,
            AiGenerationCandidate.disposition == "available",
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not previous or previous.candidate_token != request.recorded.expected_candidate_token:
        raise SourceClosureError("concurrent_change")
    prior_snapshot = previous.source_snapshot_json or {}
    frozen = deepcopy(prior_snapshot.get("source") or {})
    cases = ((prior_snapshot.get("config") or {}).get("uiRecordedCases") or {}).get("cases") or []
    retry = set(request.recorded.function_case_ids)
    if frozen.get("uiWorkflowVersion") != "ui_recorded/1.0" or not retry <= {
        case["functionCaseId"] for case in cases
    }:
        raise SourceClosureError("source_conflict")
    preserved = [c for c in cases if c["functionCaseId"] not in retry and can_import_recording(c)]
    ids = retry | {c["functionCaseId"] for c in preserved}
    frozen.update(
        retryCaseIds=request.recorded.function_case_ids,
        preservedCases=preserved,
        functionalCases=[c for c in frozen["functionalCases"] if c["caseId"] in ids],
    )
    return RecordedRetrySource(
        previous.candidate_id, previous.snapshot_id, previous.candidate_token, frozen
    )
