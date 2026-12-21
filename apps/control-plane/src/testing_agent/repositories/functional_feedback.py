"""Project only explicit human instructions from adopted, same-document candidates."""

from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.models.ai_generation_stage import AiGenerationStage
from testing_agent.models.generation_candidates import (
    AiGenerationCandidate,
    AiGenerationReviewReceipt,
    AiGenerationStageContent,
    RequirementGenerationChain,
)

FEEDBACK_STAGES = {"extracting_text", "requirement_analysis", "case_names", "detailed_cases"}


async def adopted_feedback(
    session: AsyncSession, *, requirement_id: str, stage: str, roots: list[dict[str, Any]]
) -> list[dict[str, str]]:
    """Read instructions after dispatch locks the requirement and tasks.

    Exclusions travel in the selected caseNames snapshot. Candidate edits, including
    deletion reasons, are local to that branch and never become document feedback.
    """
    root = next(
        (
            r
            for r in roots
            if r.get("resourceKind") == "requirement_document"
            and r.get("resourceId") == requirement_id
        ),
        None,
    )
    if stage not in FEEDBACK_STAGES or not root or not root.get("snapshotId"):
        return []
    c, receipt, slot = AiGenerationCandidate, AiGenerationReviewReceipt, AiGenerationStageContent
    adopted = (
        select(receipt.receipt_id)
        .where(
            receipt.stage_id == c.stage_id,
            receipt.candidate_id == c.candidate_id,
            receipt.decision == "adopted",
            receipt.result_content_token.is_not(None),
        )
        .exists()
    )
    current = (
        select(slot.stage_id)
        .where(
            slot.stage_id == c.stage_id,
            slot.source_candidate_id == c.candidate_id,
            slot.invalidated_at.is_(None),
        )
        .exists()
    )
    snapshot = c.source_snapshot_json
    rows = await session.execute(
        select(
            c.candidate_id,
            AiGenerationStage.stage,
            c.source_manifest_json,
            snapshot["revisionInstruction"].as_string(),
            snapshot["source"]["instruction"].as_string(),
        )
        .join(RequirementGenerationChain, RequirementGenerationChain.chain_id == c.chain_id)
        .join(
            AiGenerationStage,
            and_(
                AiGenerationStage.id == c.stage_id,
                AiGenerationStage.task_id == RequirementGenerationChain.task_id,
            ),
        )
        .where(
            RequirementGenerationChain.requirement_id == requirement_id,
            RequirementGenerationChain.kind.in_(("function", "requirement_analysis")),
            AiGenerationStage.stage.in_(FEEDBACK_STAGES),
            c.disposition == "available",
            or_(adopted, current),
        )
        .order_by(c.created_at, c.candidate_id)
    )
    entries = []
    for key, origin, manifest, revision, instruction in rows:
        if not any(
            all(
                item.get(k) == root.get(k)
                for k in ("resourceId", "resourceKind", "snapshotId", "contentHash")
            )
            for item in (manifest or {}).get("rootSources", [])
        ):
            continue
        text = (revision or instruction or "").strip()
        if text:
            entries.append({"id": key, "stage": origin, "text": text})
    return entries
