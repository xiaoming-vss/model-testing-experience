from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.models.generation_candidates import AiGenerationCandidate


async def freeze_candidate_for_reference(
    session: AsyncSession,
    *,
    chain_id: str,
    stage_id: str,
    candidate_id: str,
    expected_candidate_token: str,
    expected_snapshot_id: str,
) -> AiGenerationCandidate | None:
    """Simulate a concurrent reference writer in storage and locking tests."""
    candidate = await session.scalar(
        select(AiGenerationCandidate)
        .where(
            AiGenerationCandidate.candidate_id == candidate_id,
            AiGenerationCandidate.chain_id == chain_id,
            AiGenerationCandidate.stage_id == stage_id,
            AiGenerationCandidate.candidate_token == expected_candidate_token,
            AiGenerationCandidate.snapshot_id == expected_snapshot_id,
            AiGenerationCandidate.disposition == "available",
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if candidate is None:
        return None
    if candidate.frozen_at is None:
        candidate.frozen_at = datetime.now(UTC)
        await session.flush()
    return candidate
