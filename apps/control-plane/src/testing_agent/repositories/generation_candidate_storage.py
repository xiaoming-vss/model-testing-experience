"""Transaction-scoped storage primitives; not an adoption or authorization API.

Callers must lock and validate the complete source graph before using these
operations. They deliberately do not commit or create an audit receipt. The
public workflow must provide those guarantees before it can call this module.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.domain.ai_tasks import task_type_for
from testing_agent.domain.generation_chain import CANDIDATE_DELETED_REASON
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.ai_generation_stage import AiGenerationStage
from testing_agent.models.generation_candidates import (
    AiGenerationCandidate,
    AiGenerationStageContent,
    RequirementGenerationChain,
)
from testing_agent.repositories.requirement_design import requirement_scope
from testing_agent.schemas.generation_candidates import CandidateReferenceView
from testing_agent.schemas.requirement_design import DesignKind


@dataclass(frozen=True)
class CandidateEditSnapshot:
    """Validated result of an already persisted manual-edit attempt.

    The service must check the attempt belongs to the candidate's stage and
    calculate the content fingerprint before calling this storage primitive.
    """

    attempt_id: str
    content: str
    format: str
    context_json: dict[str, Any] | None
    content_hash: str


@dataclass(frozen=True)
class CandidateSummary:
    candidate_id: str
    snapshot_id: str
    candidate_token: str
    current_attempt_id: str | None
    derived_from_candidate_id: str | None
    disposition: str
    generation_mode: str
    frozen_at: datetime | None
    created_by: str
    created_at: datetime
    is_current: bool


async def candidate_stage_scope(
    session: AsyncSession, *, requirement_id: str, kind: DesignKind, stage: str
) -> tuple[str, str, AiGenerateTask] | None:
    """Resolve the stage only when its task, chain and requirement agree."""
    row = (
        await session.execute(
            select(RequirementGenerationChain.chain_id, AiGenerationStage.id, AiGenerateTask)
            .join(AiGenerateTask, AiGenerateTask.task_id == RequirementGenerationChain.task_id)
            .join(AiGenerationStage, AiGenerationStage.task_id == AiGenerateTask.task_id)
            .where(
                RequirementGenerationChain.requirement_id == requirement_id,
                RequirementGenerationChain.kind == kind,
                AiGenerateTask.task_type == task_type_for(kind),
                AiGenerationStage.stage == stage,
                *requirement_scope(requirement_id),
            )
        )
    ).one_or_none()
    return (row[0], row[1], row[2]) if row is not None else None


async def current_source_candidate_id(
    session: AsyncSession, *, chain_id: str, stage_id: str
) -> str | None:
    return await session.scalar(
        select(AiGenerationStageContent.source_candidate_id).where(
            AiGenerationStageContent.chain_id == chain_id,
            AiGenerationStageContent.stage_id == stage_id,
        )
    )


async def read_current_stage(
    session: AsyncSession, *, chain_id: str, stage_id: str
) -> tuple[AiGenerationStageContent, bool] | None:
    """Read one current slot and whether its stage is running."""
    row = (
        await session.execute(
            select(AiGenerationStageContent, AiGenerationStage.active_attempt_id)
            .join(AiGenerationStage, AiGenerationStage.id == AiGenerationStageContent.stage_id)
            .where(
                AiGenerationStageContent.chain_id == chain_id,
                AiGenerationStageContent.stage_id == stage_id,
            )
        )
    ).one_or_none()
    return (row[0], bool(row[1])) if row else None


async def list_candidate_summaries(
    session: AsyncSession, *, chain_id: str, stage_id: str, page: int, page_size: int
) -> tuple[list[CandidateSummary], int]:
    """Return bounded metadata only; caller must authorize chain and stage scope."""
    if page < 1 or not 1 <= page_size <= 100:
        raise ValueError("invalid candidate pagination")
    candidate = AiGenerationCandidate
    slot = AiGenerationStageContent
    conditions = (candidate.chain_id == chain_id, candidate.stage_id == stage_id)
    total = await session.scalar(select(func.count()).select_from(candidate).where(*conditions))
    rows = (
        await session.execute(
            select(
                candidate.candidate_id,
                candidate.snapshot_id,
                candidate.candidate_token,
                candidate.current_attempt_id,
                candidate.derived_from_candidate_id,
                candidate.disposition,
                candidate.generation_mode,
                candidate.frozen_at,
                candidate.created_by,
                candidate.created_at,
                (slot.source_candidate_id == candidate.candidate_id).label("is_current"),
            )
            .outerjoin(
                slot, (slot.stage_id == candidate.stage_id) & (slot.chain_id == candidate.chain_id)
            )
            .where(*conditions)
            .order_by(candidate.created_at.desc(), candidate.candidate_id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return [
        CandidateSummary(
            candidate_id=row.candidate_id,
            snapshot_id=row.snapshot_id,
            candidate_token=row.candidate_token,
            current_attempt_id=row.current_attempt_id,
            derived_from_candidate_id=row.derived_from_candidate_id,
            disposition=row.disposition,
            generation_mode=row.generation_mode,
            frozen_at=row.frozen_at,
            created_by=row.created_by,
            created_at=row.created_at,
            is_current=bool(row.is_current),
        )
        for row in rows
    ], total or 0


async def get_stage_candidate(
    session: AsyncSession, *, chain_id: str, stage_id: str, candidate_id: str
) -> AiGenerationCandidate | None:
    """Read the full candidate snapshot after the caller authorizes its scope."""
    return await session.scalar(
        select(AiGenerationCandidate)
        .where(
            AiGenerationCandidate.chain_id == chain_id,
            AiGenerationCandidate.stage_id == stage_id,
            AiGenerationCandidate.candidate_id == candidate_id,
        )
        .execution_options(populate_existing=True)
    )


async def edit_unfrozen_candidate_if_unchanged(
    session: AsyncSession,
    *,
    chain_id: str,
    stage_id: str,
    candidate_id: str,
    expected_candidate_token: str,
    expected_attempt_id: str,
    replacement: CandidateEditSnapshot,
) -> tuple[str, str] | None:
    """Atomically replace an unreferenced candidate's snapshot, without committing.

    The caller must authorize the operation and validate the new edit attempt.
    Once selected for reference or adopted, the candidate cannot be edited here.
    """
    token, snapshot_id = uuid4().hex, uuid4().hex
    result = await session.execute(
        update(AiGenerationCandidate)
        .where(
            AiGenerationCandidate.candidate_id == candidate_id,
            AiGenerationCandidate.chain_id == chain_id,
            AiGenerationCandidate.stage_id == stage_id,
            AiGenerationCandidate.candidate_token == expected_candidate_token,
            AiGenerationCandidate.current_attempt_id == expected_attempt_id,
            AiGenerationCandidate.disposition == "available",
            AiGenerationCandidate.frozen_at.is_(None),
        )
        .values(
            current_attempt_id=replacement.attempt_id,
            snapshot_id=snapshot_id,
            candidate_token=token,
            content=replacement.content,
            format=replacement.format,
            context_json=replacement.context_json,
            content_hash=replacement.content_hash,
        )
    )
    if cast(CursorResult[Any], result).rowcount != 1:
        return None
    return token, snapshot_id


async def reject_candidate_if_unchanged(
    session: AsyncSession,
    *,
    chain_id: str,
    stage_id: str,
    candidate_id: str,
    expected_candidate_token: str,
) -> str | None:
    """Reject one available candidate, unless it is current.

    Authorization and audit receipts are service responsibilities. The
    candidate and slot use the same lock order as the current-content
    replacement primitive.
    """
    candidate = await session.scalar(
        select(AiGenerationCandidate)
        .where(
            AiGenerationCandidate.candidate_id == candidate_id,
            AiGenerationCandidate.chain_id == chain_id,
            AiGenerationCandidate.stage_id == stage_id,
            AiGenerationCandidate.candidate_token == expected_candidate_token,
            AiGenerationCandidate.disposition == "available",
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if candidate is None:
        return None
    current = await session.scalar(
        select(AiGenerationStageContent)
        .where(
            AiGenerationStageContent.stage_id == stage_id,
            AiGenerationStageContent.chain_id == chain_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if current is None or current.source_candidate_id == candidate_id:
        return None
    token = uuid4().hex
    candidate.disposition = "rejected"
    candidate.candidate_token = token
    await session.flush()
    return token


async def delete_candidate_if_unchanged(
    session: AsyncSession,
    *,
    chain_id: str,
    stage_id: str,
    candidate_id: str,
    expected_candidate_token: str,
) -> bool:
    """Physically delete one available or rejected candidate, unless it is current.

    Derived candidates are kept and lose only their provenance pointer. The
    attempt that produced the candidate is marked as invalidated so run history
    still classifies the deleted result as rejected. Authorization and audit
    receipts are service responsibilities.
    """
    candidate = await session.scalar(
        select(AiGenerationCandidate)
        .where(
            AiGenerationCandidate.candidate_id == candidate_id,
            AiGenerationCandidate.chain_id == chain_id,
            AiGenerationCandidate.stage_id == stage_id,
            AiGenerationCandidate.candidate_token == expected_candidate_token,
            AiGenerationCandidate.disposition.in_(("available", "rejected")),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if candidate is None:
        return False
    current = await session.scalar(
        select(AiGenerationStageContent)
        .where(
            AiGenerationStageContent.stage_id == stage_id,
            AiGenerationStageContent.chain_id == chain_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if current is None or current.source_candidate_id == candidate_id:
        return False
    attempt_id = candidate.current_attempt_id or candidate.origin_attempt_id
    if attempt_id:
        await session.execute(
            update(AiGenerationAttempt)
            .where(AiGenerationAttempt.id == attempt_id)
            .values(
                invalidated_at=datetime.now(UTC),
                invalidated_reason=CANDIDATE_DELETED_REASON,
            )
        )
    await session.execute(
        update(AiGenerationCandidate)
        .where(AiGenerationCandidate.derived_from_candidate_id == candidate_id)
        .values(derived_from_candidate_id=None)
    )
    await session.delete(candidate)
    await session.flush()
    return True


async def lock_stage_content(
    session: AsyncSession, *, chain_id: str, stage_id: str
) -> AiGenerationStageContent | None:
    """Lock one stage slot for caller-owned validation and update."""
    return await session.scalar(
        select(AiGenerationStageContent)
        .where(
            AiGenerationStageContent.chain_id == chain_id,
            AiGenerationStageContent.stage_id == stage_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def replace_current_if_unchanged(
    session: AsyncSession,
    *,
    stage_id: str,
    expected_content_token: str,
    candidate_id: str,
    expected_candidate_token: str,
    actor_id: str,
    comment: str,
) -> str | None:
    """Copy one locked candidate into its stage slot using compare-and-swap.

    A return of None means the candidate/slot changed or is unavailable. This
    only enforces local storage invariants, not upstream or root-source validity.
    """
    candidate = await session.scalar(
        select(AiGenerationCandidate)
        .where(
            AiGenerationCandidate.candidate_id == candidate_id,
            AiGenerationCandidate.stage_id == stage_id,
            AiGenerationCandidate.candidate_token == expected_candidate_token,
            AiGenerationCandidate.disposition == "available",
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if candidate is None:
        return None
    token = uuid4().hex
    result = await session.execute(
        update(AiGenerationStageContent)
        .where(
            AiGenerationStageContent.stage_id == stage_id,
            AiGenerationStageContent.chain_id == candidate.chain_id,
            AiGenerationStageContent.content_token == expected_content_token,
        )
        .values(
            content=candidate.content,
            format=candidate.format,
            context_json=candidate.context_json,
            content_hash=candidate.content_hash,
            basis_hash=candidate.basis_hash,
            content_token=token,
            source_manifest_json=candidate.source_manifest_json,
            source_snapshot_json=candidate.source_snapshot_json,
            lineage_hash=candidate.lineage_hash,
            source_attempt_id=candidate.current_attempt_id,
            source_candidate_id=candidate.candidate_id,
            confirmed_by=actor_id,
            confirmed_at=datetime.now(UTC),
            comment=comment,
            invalidated_at=None,
            invalidated_reason=None,
        )
    )
    if cast(CursorResult[Any], result).rowcount != 1:
        return None
    if candidate.frozen_at is None:
        candidate.frozen_at = datetime.now(UTC)
        await session.flush()
    return token


async def clear_current_if_unchanged(
    session: AsyncSession, *, stage_id: str, expected_content_token: str
) -> str | None:
    """Clear the slot without deleting its identity or reusing its old token."""
    token = uuid4().hex
    result = await session.execute(
        update(AiGenerationStageContent)
        .where(
            AiGenerationStageContent.stage_id == stage_id,
            AiGenerationStageContent.content_token == expected_content_token,
        )
        .values(
            content=None,
            format=None,
            context_json=None,
            content_hash=None,
            basis_hash=None,
            content_token=token,
            source_manifest_json=None,
            source_snapshot_json=None,
            lineage_hash=None,
            source_attempt_id=None,
            source_candidate_id=None,
            confirmed_by=None,
            confirmed_at=None,
            comment=None,
            invalidated_at=None,
            invalidated_reason=None,
        )
    )
    return token if cast(CursorResult[Any], result).rowcount == 1 else None


def _references_candidate(manifest: object, candidate_id: str) -> bool:
    if not isinstance(manifest, dict):
        return False
    for key in ("selectedSources", "sources"):
        rows = manifest.get(key)
        if isinstance(rows, list) and any(
            isinstance(row, dict) and row.get("candidateId") == candidate_id for row in rows
        ):
            return True
    return False


async def find_candidate_blocking_references(
    session: AsyncSession, *, requirement_id: str, candidate_id: str, lock: bool = False
) -> list[CandidateReferenceView]:
    """Writers hold the requirement lock. Read attempts before results so completion
    cannot move a reference from an active attempt to a candidate between scans.
    """
    chain, stage = RequirementGenerationChain, AiGenerationStage
    attempt, candidate, slot = AiGenerationAttempt, AiGenerationCandidate, AiGenerationStageContent
    # Claim commits before the first heartbeat. Keep that lease window protected too.
    inputs = attempt.input_snapshot_json
    attempts = (
        select(
            chain.kind,
            stage.stage,
            attempt.id,
            inputs["candidateInput"],
            inputs["revisionParent"]["candidateId"].as_string(),
        )
        .select_from(chain)
        .join(stage, stage.task_id == chain.task_id)
        .join(attempt, attempt.stage_id == stage.id)
        .where(
            chain.requirement_id == requirement_id,
            attempt.status.in_(("pending", "claimed", "running")),
        )
        .order_by(attempt.id)
    )
    snapshot = candidate.source_snapshot_json
    candidates = (
        select(
            chain.kind,
            stage.stage,
            candidate.candidate_id,
            candidate.source_manifest_json,
            snapshot["candidateProtocol"].as_string(),
            snapshot["revisionParent"]["candidateId"].as_string(),
        )
        .select_from(chain)
        .join(candidate, candidate.chain_id == chain.chain_id)
        .join(stage, stage.id == candidate.stage_id)
        .where(chain.requirement_id == requirement_id)
        .order_by(candidate.candidate_id)
    )
    slots = (
        select(chain.kind, slot.stage, slot.source_candidate_id)
        .select_from(chain)
        .join(slot, slot.chain_id == chain.chain_id)
        .where(chain.requirement_id == requirement_id)
        .order_by(slot.stage_id)
    )
    if lock:
        attempts = attempts.with_for_update()
        candidates = candidates.with_for_update()
        slots = slots.with_for_update()
    refs: list[CandidateReferenceView] = []
    for kind, name, attempt_id, manifest, parent_id in await session.execute(attempts):
        if _references_candidate(manifest, candidate_id) or parent_id == candidate_id:
            refs.append(
                CandidateReferenceView(
                    chain_kind=kind, stage=name, attempt_id=attempt_id, relation="active_attempt"
                )
            )
    rows = (await session.execute(candidates)).all()
    current = set()
    for kind, name, source_id in await session.execute(slots):
        current.add(source_id)
        if source_id == candidate_id:
            refs.append(
                CandidateReferenceView(
                    chain_kind=kind,
                    stage=name,
                    candidate_id=source_id,
                    relation="current",
                    is_current=True,
                )
            )
    for kind, name, other_id, manifest, protocol, parent_id in rows:
        if other_id == candidate_id:
            continue
        if _references_candidate(manifest, candidate_id):
            refs.append(
                CandidateReferenceView(
                    chain_kind=kind,
                    stage=name,
                    candidate_id=other_id,
                    relation="downstream",
                    is_current=other_id in current,
                )
            )
        if protocol == "single-current/2" and parent_id == candidate_id:
            refs.append(
                CandidateReferenceView(
                    chain_kind=kind,
                    stage=name,
                    candidate_id=other_id,
                    relation="revision_parent",
                    is_current=other_id in current,
                )
            )
    return refs


async def current_source_versions(
    session: AsyncSession,
    requirement_id: str,
) -> dict[tuple[str, str], tuple[str | None, str | None]]:
    """Read slot identities together, including slots whose adoption was cleared."""
    chain, slot, candidate = (
        RequirementGenerationChain,
        AiGenerationStageContent,
        AiGenerationCandidate,
    )
    rows = await session.execute(
        select(chain.kind, slot.stage, slot.source_candidate_id, candidate.snapshot_id)
        .select_from(chain)
        .join(slot, slot.chain_id == chain.chain_id)
        .outerjoin(
            candidate,
            (candidate.candidate_id == slot.source_candidate_id)
            & (candidate.stage_id == slot.stage_id),
        )
        .where(chain.requirement_id == requirement_id)
    )
    return {(kind, stage): (key, snapshot) for kind, stage, key, snapshot in rows}
