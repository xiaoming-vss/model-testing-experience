"""Unreviewed functional cases live only on a failed, lease-checked attempt."""

# transaction-bound: check the failed attempt under the dispatch parent locks before queueing.

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.errors import ErrBadRequest, ErrNotFound, dynamic_error
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.repositories.generation_candidate_storage import candidate_stage_scope
from testing_agent.schemas.generation_candidates import FunctionalReviewDraftView
from testing_agent.services.ai_task_output import validate_function_candidate_cases
from testing_agent.services.generation_application_scope import GenerationApplicationScope
from testing_agent.services.generation_artifact_validation import strict_json_object
from testing_agent.services.generation_chain import GenerationChainService


def save_draft(attempt: AiGenerationAttempt, content: str) -> None:
    """Only complete batches may be resumed. Never publish them as stage content."""
    if attempt.operation != "generate" or attempt.status != "running":
        raise ErrBadRequest()
    data = strict_json_object(content)
    try:
        fields = {
            "partial",
            "cases",
            "targets",
            "activeTargets",
            "pendingTestPoints",
            "findings",
            "effectiveDecisions",
        }
        if (
            data.keys() != fields | {"version"}
            or data["version"] != 1
            or type(data["partial"]) is not bool
            or not all(isinstance(data[k], list) for k in fields - {"partial"})
        ):
            raise ValueError
        cases = data["cases"]
        active = {t["id"]: t for t in data["activeTargets"]}
        ids = {t["id"] for t in data["targets"]}
        if (
            not cases
            or len(active) != len(data["activeTargets"])
            or not active.keys() <= ids
            or len(ids) != len(data["targets"])
            or {row["generationTargetId"] for row in cases} != active.keys()
            or len({row["case_id"] for row in cases}) != len(cases)
        ):
            raise ValueError
        validate_function_candidate_cases(cases)
        for row in cases:
            target = active[row["generationTargetId"]]
            if (
                not row["case_id"]
                or row["case_module"] != target["module"]
                or row["sourcePoints"] != target["pointRefs"]
                or len(row["test_steps"]) != len(row["expected_results"])
            ):
                raise ValueError
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ErrBadRequest() from exc
    attempt.output_format = "review_draft"
    attempt.output_content = content


async def _draft(
    session: AsyncSession, stage_id: str, actor_id: str, attempt_id: str
) -> AiGenerationAttempt:
    attempt = await session.scalar(
        select(AiGenerationAttempt).where(
            AiGenerationAttempt.stage_id == stage_id,
            AiGenerationAttempt.id == attempt_id,
            AiGenerationAttempt.requested_by == actor_id,
            AiGenerationAttempt.status == "failed",
            AiGenerationAttempt.output_format == "review_draft",
        )
    )
    if not attempt or not attempt.output_content:
        raise ErrNotFound()
    return attempt


async def read_draft(
    chain: GenerationChainService, requirement_id: str, actor_id: str, attempt_id: str
) -> FunctionalReviewDraftView:
    scope = GenerationApplicationScope(chain, action="execute")
    await scope.authorize(requirement_id, actor_id)
    row = await candidate_stage_scope(
        scope.session, requirement_id=requirement_id, kind="function", stage="detailed_cases"
    )
    if not row:
        raise ErrNotFound()
    attempt = await _draft(scope.session, row[1], actor_id, attempt_id)
    snapshot = attempt.input_snapshot_json or {}
    draft = strict_json_object(attempt.output_content or "")
    return FunctionalReviewDraftView(
        attempt_id=attempt_id,
        cases=draft["cases"],
        partial=draft["partial"],
        connection_id=snapshot["llmConnectionId"],
        generation_mode=snapshot["candidateInput"]["generationMode"],
        source_selections=snapshot["reviewSelections"],
        instruction=snapshot["source"].get("instruction") or "",
    )


async def resume_draft(
    session: AsyncSession, stage_id: str, actor_id: str, attempt_id: str, snapshot: dict[str, Any]
) -> dict[str, Any]:
    """Called under parent locks after fresh resolution of all source tokens."""
    prior = await _draft(session, stage_id, actor_id, attempt_id)
    previous = prior.input_snapshot_json or {}
    if (
        any(
            previous[k] != snapshot[k]
            for k in ("candidateBasisHash", "llmConnectionId", "config", "reviewSelections")
        )
        or previous["candidateInput"]["generationMode"]
        != snapshot["candidateInput"]["generationMode"]
    ):
        raise dynamic_error(ErrBadRequest, "草稿依据、模型或生成范围已变化，请重新生成完整用例")
    return strict_json_object(prior.output_content or "")
