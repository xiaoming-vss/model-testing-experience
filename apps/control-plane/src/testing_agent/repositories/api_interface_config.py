"""Scoped reads and local attempt allocation for interface configuration."""

from datetime import datetime
from typing import Any, cast
from uuid import uuid4

from sqlalchemy import Select, and_, func, literal, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.errors import ErrNotFound
from testing_agent.domain.api_interface_config import (
    CONFIG_REF,
    CONFIG_RUN,
    CONFIG_VERSION,
    OBSERVED_CAPTURE_FAILURE,
)
from testing_agent.domain.api_interface_match import MATCH_STAGE, MATCH_TYPE
from testing_agent.domain.generation_chain import API_INTERFACE_CONFIG
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.ai_generation_stage import AiGenerationStage
from testing_agent.models.api_interface_match import (
    ApiInterfaceMatchConfirmation,
    ApiInterfaceMatchRun,
)
from testing_agent.models.generation_candidates import (
    AiGenerationCandidate,
    AiGenerationReviewReceipt,
    AiGenerationStageContent,
)
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.ai_generate_task import AiGenerateTaskRepository
from testing_agent.repositories.generation_candidate_storage import (
    candidate_stage_scope,
    current_source_candidate_id,
    lock_stage_content,
)
from testing_agent.repositories.requirement_design import requirement_scope
from testing_agent.schemas.requirement_design import DesignKind


async def configuration_candidate(
    session: AsyncSession, chain_id: str, stage_id: str, candidate_id: str, *, lock: bool = False
) -> AiGenerationCandidate | None:
    query = select(AiGenerationCandidate).where(
        AiGenerationCandidate.chain_id == chain_id,
        AiGenerationCandidate.stage_id == stage_id,
        AiGenerationCandidate.candidate_id == candidate_id,
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return await session.scalar(query)


async def configuration_adoption(
    session: AsyncSession, *, chain_id: str, stage_id: str, candidate_id: str, content_token: str
) -> tuple[AiGenerationReviewReceipt, AiGenerationCandidate] | None:
    """Resolve one recorded adoption, including when it no longer owns the current slot."""
    receipt = AiGenerationReviewReceipt
    candidate = AiGenerationCandidate
    return (
        (
            await session.execute(
                select(receipt, candidate)
                .join(candidate, candidate.candidate_id == receipt.candidate_id)
                .where(
                    receipt.stage_id == stage_id,
                    receipt.decision == "adopted",
                    receipt.candidate_id == candidate_id,
                    receipt.result_content_token == content_token,
                    candidate.chain_id == chain_id,
                    candidate.stage_id == stage_id,
                    candidate.current_attempt_id == receipt.attempt_id,
                )
            )
        )
        .tuples()
        .one_or_none()
    )


async def latest_configuration_adopted_token(
    session: AsyncSession, candidate_id: str, attempt_id: str
) -> str | None:
    """Select a token for the immutable attempt already authorized by the caller."""
    receipt = AiGenerationReviewReceipt
    candidate = AiGenerationCandidate
    return await session.scalar(
        select(receipt.result_content_token)
        .join(
            candidate,
            and_(
                candidate.candidate_id == receipt.candidate_id,
                candidate.stage_id == receipt.stage_id,
            ),
        )
        .where(
            receipt.candidate_id == candidate_id,
            receipt.attempt_id == attempt_id,
            candidate.current_attempt_id == attempt_id,
            receipt.decision == "adopted",
            receipt.result_content_token.is_not(None),
            receipt.result_content_token != "",
        )
        .order_by(receipt.created_at.desc(), receipt.receipt_id.desc())
        .limit(1)
    )


async def latest_configuration_extraction(
    session: AsyncSession,
    *,
    stage_id: str,
    candidate: AiGenerationCandidate,
    adoption: AiGenerationReviewReceipt,
) -> tuple[str, str] | None:
    attempt = AiGenerationAttempt
    reference = attempt.input_snapshot_json["source"][CONFIG_REF]
    token = reference["contentToken"].as_string()
    identity = token == adoption.result_content_token
    if adoption.continuation_request_id:
        # Before adoption tokens were frozen, only the reserved first dispatch can be recovered.
        identity = or_(
            identity,
            and_(token.is_(None), attempt.worker_task_id == adoption.continuation_request_id),
        )
    return (
        (
            await session.execute(
                select(attempt.id, attempt.status)
                .where(
                    attempt.stage_id == stage_id,
                    attempt.operation == "generate",
                    reference["schemaVersion"].as_string() == CONFIG_VERSION,
                    reference["candidateId"].as_string() == candidate.candidate_id,
                    reference["snapshotId"].as_string() == candidate.snapshot_id,
                    identity,
                )
                .order_by(attempt.attempt_no.desc())
                .limit(1)
            )
        )
        .tuples()
        .one_or_none()
    )


async def has_adopted_configuration(session: AsyncSession, requirement_id: str) -> bool:
    scope = await candidate_stage_scope(
        session, requirement_id=requirement_id, kind="api", stage=API_INTERFACE_CONFIG
    )
    return bool(
        scope and await current_source_candidate_id(session, chain_id=scope[0], stage_id=scope[1])
    )


async def configuration_contents(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    result = await session.execute(
        select(AiGenerationCandidate.candidate_id, AiGenerationCandidate.content).where(
            AiGenerationCandidate.candidate_id.in_(ids)
        )
    )
    return dict(result.tuples().all())


def _configuration_run_stage(stage_id: str):
    return and_(
        AiGenerationAttempt.stage_id == stage_id,
        AiGenerationAttempt.input_snapshot_json["source"][CONFIG_RUN]["schemaVersion"].as_string()
        == CONFIG_VERSION,
    )


async def _configuration_attempt_query(
    session: AsyncSession, requirement_id: str, attempt_id: str | None
) -> Select[tuple[AiGenerationAttempt]] | None:
    scope = await candidate_stage_scope(
        session, requirement_id=requirement_id, kind=cast(DesignKind, MATCH_TYPE), stage=MATCH_STAGE
    )
    if scope is None:
        return None
    query = (
        select(AiGenerationAttempt)
        .where(_configuration_run_stage(scope[1]))
        .order_by(AiGenerationAttempt.attempt_no.desc())
        .limit(1)
    )
    if attempt_id is not None:
        query = query.where(AiGenerationAttempt.id == attempt_id)
    return query


async def configuration_attempt(
    session: AsyncSession, requirement_id: str, attempt_id: str | None
) -> AiGenerationAttempt | None:
    query = await _configuration_attempt_query(session, requirement_id, attempt_id)
    return await session.scalar(query) if query is not None else None


async def is_generated_configuration_version(
    session: AsyncSession, stage_id: str, attempt_id: str
) -> bool:
    attempt = AiGenerationAttempt
    return (
        await session.scalar(
            select(attempt.id).where(
                attempt.id == attempt_id,
                attempt.stage_id == stage_id,
                attempt.operation == "generate",
                attempt.status == "success",
            )
        )
        is not None
    )


async def record_configuration_update(session: AsyncSession, requirement_id: str) -> None:
    """Remember the capture failure already visible to this committed configuration write."""
    scope = await candidate_stage_scope(
        session, requirement_id=requirement_id, kind="api", stage=API_INTERFACE_CONFIG
    )
    if scope is None:
        raise ErrNotFound()
    slot = await lock_stage_content(session, chain_id=scope[0], stage_id=scope[1])
    if slot is None:
        raise ErrNotFound()
    query = await _configuration_attempt_query(session, requirement_id, None)
    observed = ""
    if query is not None:
        attempt = AiGenerationAttempt
        # The project lock serializes HTTP completion and writes. Read the current attempt
        # under its row lock so background lease expiry also has a definite order.
        row = (
            await session.execute(
                query.with_only_columns(attempt.id, attempt.status).with_for_update()
            )
        ).one_or_none()
        if row is not None and row.status in {"failed", "error", "canceled"}:
            observed = row.id
    slot.context_json = {**(slot.context_json or {}), OBSERVED_CAPTURE_FAILURE: observed}


async def configuration_match_outputs(
    session: AsyncSession, requirement_id: str, attempt_ids: set[str]
) -> dict[str, str]:
    """Read the successful configuration matches referenced by the authorized requirement."""
    if not attempt_ids:
        return {}
    scope = await candidate_stage_scope(
        session, requirement_id=requirement_id, kind=cast(DesignKind, MATCH_TYPE), stage=MATCH_STAGE
    )
    if scope is None:
        return {}
    rows = await session.execute(
        select(AiGenerationAttempt.id, AiGenerationAttempt.output_content).where(
            _configuration_run_stage(scope[1]),
            AiGenerationAttempt.id.in_(attempt_ids),
            AiGenerationAttempt.status == "success",
        )
    )
    return {identifier: output for identifier, output in rows if output is not None}


async def local_configuration_attempt(
    session: AsyncSession, *, stage_id: str, actor_id: str, operation: str, **values
) -> AiGenerationAttempt:
    """Allocate a successful local attempt under the caller's configuration stage lock."""
    number = await session.scalar(
        select(AiGenerationAttempt.attempt_no)
        .where(AiGenerationAttempt.stage_id == stage_id)
        .order_by(AiGenerationAttempt.attempt_no.desc())
        .limit(1)
        .with_for_update()
    )
    attempt = AiGenerationAttempt(
        id=uuid4().hex,
        stage_id=stage_id,
        attempt_no=(number or 0) + 1,
        requested_by=actor_id,
        operation=operation,
        output_format="json",
        status="success",
        **values,
    )
    session.add(attempt)
    await session.flush()
    return attempt


async def legacy_api_task(
    session: AsyncSession, requirement_id: str, *, task_id: str, lock: bool = False
) -> AiGenerateTask | None:
    query = select(AiGenerateTask).where(
        AiGenerateTask.task_type == "api_case_generate",
        AiGenerateTask.task_id == task_id,
        *requirement_scope(requirement_id),
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return await session.scalar(query)


async def legacy_api_task_selections(
    session: AsyncSession, requirement_id: str, identifiers: set[str]
) -> dict[str, list[str]]:
    if not identifiers:
        return {}
    rows = await session.execute(
        select(AiGenerateTask.task_id, AiGenerateTask.interface_ids_json).where(
            AiGenerateTask.task_type == "api_case_generate",
            AiGenerateTask.task_id.in_(identifiers),
            *requirement_scope(requirement_id),
        )
    )
    return {identifier: ids for identifier, ids in rows if ids}


def _legacy_manual_task_filters(requirement_id: str):
    task = AiGenerateTask
    return (
        *requirement_scope(requirement_id),
        task.task_type == "api_case_generate",
        task.interface_ids_json[0].as_string().is_not(None),
    )


def _legacy_interface_sources(requirement_id: str):
    task = AiGenerateTask
    confirmation = ApiInterfaceMatchConfirmation
    manual = select(
        task.task_id.label("source_id"), literal("manual_task").label("kind"), task.created_at
    ).where(
        *_legacy_manual_task_filters(requirement_id),
    )
    confirmed = (
        select(confirmation.confirmation_id, literal("confirmed_match"), confirmation.created_at)
        .join(ApiInterfaceMatchRun, ApiInterfaceMatchRun.run_id == confirmation.run_id)
        .join(task, task.task_id == confirmation.snapshot_json["source"]["taskId"].as_string())
        .where(
            ApiInterfaceMatchRun.requirement_id == requirement_id,
            confirmation.snapshot_json["source"]["requirementId"].as_string() == requirement_id,
            task.task_type == "api_case_generate",
            *requirement_scope(requirement_id),
        )
    )
    return union_all(manual, confirmed).subquery()


async def legacy_interface_source_count(session: AsyncSession, requirement_id: str) -> int:
    return (
        await session.scalar(
            select(func.count()).select_from(_legacy_interface_sources(requirement_id))
        )
        or 0
    )


async def precutover_capture_has_ambiguous_history(
    session: AsyncSession, task: AiGenerateTask
) -> bool:
    """Apply the old publication guard to a capture bound before knownBase was written."""
    if not task.interface_ids_json:
        manual = (
            await session.scalars(
                select(AiGenerateTask.task_id)
                .where(*_legacy_manual_task_filters(task.requirement_id))
                .limit(2)
            )
        ).all()
        if len(manual) != 1:
            return len(manual) > 1

    # The old guard preferred the bound manual task and counted only the current confirmation.
    scope = await candidate_stage_scope(
        session,
        requirement_id=task.requirement_id,
        kind=cast(DesignKind, MATCH_TYPE),
        stage=MATCH_STAGE,
    )
    if scope is None:
        return False
    return bool(
        await session.scalar(
            select(ApiInterfaceMatchConfirmation.confirmation_id)
            .join(
                AiGenerationStageContent,
                AiGenerationStageContent.source_candidate_id
                == ApiInterfaceMatchConfirmation.candidate_id,
            )
            .where(
                AiGenerationStageContent.chain_id == scope[0],
                AiGenerationStageContent.stage_id == scope[1],
            )
            .limit(1)
        )
    )


async def page_legacy_interface_sources(
    session: AsyncSession, requirement_id: str, *, offset: int, limit: int
) -> list[tuple[str, str]]:
    sources = _legacy_interface_sources(requirement_id)
    rows = await session.execute(
        select(sources.c.source_id, sources.c.kind)
        .order_by(sources.c.created_at.desc(), sources.c.kind, sources.c.source_id)
        .offset(offset)
        .limit(limit)
    )
    return [(identifier, kind) for identifier, kind in rows]


async def active_match_attempt(
    session: AsyncSession, stage_id: str, *, lock: bool = True
) -> str | None:
    query = select(AiGenerationStage.active_attempt_id).where(AiGenerationStage.id == stage_id)
    return await session.scalar(query.with_for_update() if lock else query)


async def configuration_attempt_status(
    session: AsyncSession, requirement_id: str, attempt_id: str | None
) -> tuple[str, str, dict[str, Any] | None, datetime] | None:
    """Read attempt identity and public result metadata without loading Worker diagnostics."""
    query = await _configuration_attempt_query(session, requirement_id, attempt_id)
    if query is None:
        return None
    attempt = AiGenerationAttempt
    row = (
        await session.execute(
            query.with_only_columns(
                attempt.id,
                attempt.status,
                attempt.output_context_json[CONFIG_RUN],
                func.coalesce(attempt.finished_at, attempt.created_at),
            )
        )
    ).one_or_none()
    return (row[0], row[1], row[2], row[3]) if row else None


async def lock_configuration_completion_scope(session: AsyncSession, queue_id: str) -> bool:
    """Lock the requirement before the queue for completion that writes a second stage."""
    row = (
        await session.execute(
            select(
                AiGenerateTask.project_id,
                AiGenerateTask.sprint_id,
                AiGenerateTask.requirement_id,
                AiGenerateTask.task_id,
                AiGenerationAttempt.input_snapshot_json["source"][CONFIG_RUN]["taskId"].as_string(),
            )
            .select_from(WorkerTask)
            .join(AiGenerationAttempt, AiGenerationAttempt.id == WorkerTask.run_id)
            .join(AiGenerationStage, AiGenerationStage.id == AiGenerationAttempt.stage_id)
            .join(AiGenerateTask, AiGenerateTask.task_id == AiGenerationStage.task_id)
            .where(
                WorkerTask.domain == "ai",
                WorkerTask.task_id == queue_id,
                WorkerTask.task_type == MATCH_TYPE,
            )
        )
    ).one_or_none()
    if row is None or not row[4]:
        return False
    project_id, sprint_id, requirement_id, match_task_id, api_task_id = row
    await session.rollback()
    tasks = AiGenerateTaskRepository(session)
    await tasks.get_project_for_update(project_id)
    await tasks.get_sprint_for_update(sprint_id)
    await tasks.get_requirement_for_update(requirement_id)
    for task_id in sorted({match_task_id, api_task_id}):
        await tasks.get_task_for_update(task_id)
    return True
