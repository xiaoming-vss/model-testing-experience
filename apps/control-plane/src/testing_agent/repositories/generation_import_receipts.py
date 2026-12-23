"""Idempotent, self-contained receipts for current-content formal imports."""

from collections.abc import Mapping
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any, cast
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.errors import ErrBadRequest, dynamic_error
from testing_agent.domain.generation_import_evidence import import_source_evidence
from testing_agent.domain.generation_import_source import CurrentImportSource
from testing_agent.models.ai_generate_import import AiGenerateImport, AiGenerateImportRequest
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.api_case import ApiCase
from testing_agent.models.api_collection import ApiCollection
from testing_agent.models.function_test_case import FunctionTestCase
from testing_agent.models.function_test_suite import FunctionTestSuite
from testing_agent.models.generation_candidates import RequirementGenerationChain
from testing_agent.models.project import Project
from testing_agent.models.requirement import Requirement
from testing_agent.models.sprint import Sprint
from testing_agent.models.ui_test_case import UiTestCase


def import_record_view(record: AiGenerateImport) -> dict[str, Any]:
    result: dict[str, Any] = {
        "importId": record.import_id,
        "targetType": record.target_type,
        "targetId": record.target_id,
        "changedCaseIds": record.changed_case_ids_json,
        "targetCaseCount": record.target_case_count,
    }
    snapshot = record.source_snapshot_json or {}
    case_sources = snapshot.get("apiMatchCaseSources")
    if record.kind == "api" and isinstance(case_sources, dict):
        fields = {
            "caseOrderNo",
            "designCaseId",
            "interfaceKey",
            "interfaceId",
            "recordVersion",
            "actionIds",
            "constraintIds",
            "name",
        }
        result["apiMatchCaseSources"] = {
            case_id: {
                key: deepcopy(value)
                for key, value in source.items()
                if key in fields
                and (
                    type(value) in (str, int)
                    or (isinstance(value, list) and all(isinstance(item, str) for item in value))
                )
            }
            for case_id in record.changed_case_ids_json
            if isinstance(source := case_sources.get(case_id), dict)
        }
        gaps = snapshot.get("apiMatchCoverageGaps")
        if isinstance(gaps, list):
            result["apiMatchCoverageGaps"] = [
                {
                    key: value
                    for key, value in gap.items()
                    if key in {"code", "interfaceKey", "actionId", "constraintId"}
                    and isinstance(value, str)
                }
                for gap in gaps
                if isinstance(gap, dict)
            ]
        if record.source_candidate_id:
            result["sourceCandidateId"] = record.source_candidate_id
    return result


async def read_api_import_record(
    session: AsyncSession, *, requirement_id: str, chain_id: str, import_id: str
) -> dict[str, Any] | None:
    """Read an import receipt within the caller-authorized current chain and target."""
    record = await session.scalar(
        select(AiGenerateImport)
        .join(AiGenerateTask, AiGenerateTask.task_id == AiGenerateImport.task_id)
        .join(
            RequirementGenerationChain, RequirementGenerationChain.task_id == AiGenerateTask.task_id
        )
        .join(ApiCollection, ApiCollection.collection_id == AiGenerateImport.target_id)
        .where(
            AiGenerateImport.import_id == import_id,
            AiGenerateImport.source_kind == "current",
            AiGenerateImport.kind == "api",
            AiGenerateImport.stage == "generate",
            AiGenerateImport.target_type == "api_collection",
            AiGenerateImport.requirement_id == requirement_id,
            AiGenerateTask.requirement_id == requirement_id,
            RequirementGenerationChain.chain_id == chain_id,
            ApiCollection.requirement_id == requirement_id,
            ApiCollection.project_id == AiGenerateTask.project_id,
        )
    )
    return import_record_view(record) if record is not None else None


async def read_completed_import_request(
    session: AsyncSession, *, request_id: str, fingerprint: str, requirement_id: str, actor_id: str
) -> dict[str, Any] | None:
    """Read a committed replay without requiring live generation sources."""
    row = await session.scalar(
        select(AiGenerateImportRequest)
        .where(AiGenerateImportRequest.request_id == request_id)
        .execution_options(populate_existing=True)
    )
    if row is None:
        return None
    if (
        row.request_fingerprint != fingerprint
        or row.requirement_id != requirement_id
        or row.actor_id != actor_id
        or row.completed_at is None
        or not isinstance(row.result_json, dict)
    ):
        raise dynamic_error(ErrBadRequest, "请求标识已用于其他导入或回执不完整")
    return deepcopy(row.result_json)


async def reserve_import_request(
    session: AsyncSession, *, request_id: str, fingerprint: str, requirement_id: str, actor_id: str
) -> tuple[AiGenerateImportRequest, bool]:
    """Reserve or replay a completed request; caller owns outer transaction."""
    query = (
        select(AiGenerateImportRequest)
        .where(AiGenerateImportRequest.request_id == request_id)
        .execution_options(populate_existing=True)
    )
    row = await session.scalar(query)
    if row is None:
        reserved = AiGenerateImportRequest(
            request_id=request_id,
            request_fingerprint=fingerprint,
            requirement_id=requirement_id,
            actor_id=actor_id,
        )
        try:
            async with session.begin_nested():
                session.add(reserved)
                await session.flush()
            return reserved, False
        except IntegrityError:
            pass
        except OperationalError as exc:
            if (getattr(exc.orig, "args", ()) or (None,))[0] in {1205, 1213, 3572}:
                raise dynamic_error(ErrBadRequest, "导入请求正在处理中，请稍后重试") from exc
            raise
    row = await session.scalar(query.with_for_update())
    if row is None:
        raise dynamic_error(ErrBadRequest, "导入请求正在处理中，请稍后重试")
    if (
        row.request_fingerprint != fingerprint
        or row.requirement_id != requirement_id
        or row.actor_id != actor_id
        or row.completed_at is None
        or not isinstance(row.result_json, dict)
    ):
        raise dynamic_error(ErrBadRequest, "请求标识已用于其他导入或回执不完整")
    return row, True


async def record_current_import(
    session: AsyncSession,
    *,
    request: AiGenerateImportRequest,
    source: CurrentImportSource,
    target_id: str,
    actor_id: str,
    changes: list[dict[str, Any]],
    function_review: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Record imported targets and point each target to its durable receipt.

    The caller must hold source/target locks, apply assets in this transaction,
    and ensure no external commit occurs before these receipts are persisted.
    Change IDs are rechecked against their actual target, not trusted blindly.
    """
    if (
        request.completed_at is not None
        or request.result_json is not None
        or request.actor_id != actor_id
        or request.requirement_id != source.requirement_id
        or not changes
    ):
        raise ErrBadRequest()
    expected_type = {
        "function": "function_suite",
        "api": "api_collection",
        "ui": "ui_case_library",
        "perf": "perf_suite",
    }.get(source.kind)
    if expected_type is None:
        raise ErrBadRequest()
    evidence = import_source_evidence(source.source_snapshot)
    evidence["upstreamOutputs"] = deepcopy(list(source.upstream_outputs))
    if function_review is not None:
        evidence["functionReview"] = dict(function_review)
    now = datetime.now(UTC)
    records = []
    changed_ids: set[str] = set()
    seen_targets: set[str] = set()
    target: Any
    parent: Any
    for change in changes:
        identifier = change.get("targetId")
        ids = change.get("changedCaseIds")
        actions = change.get("historyActions")
        reused = change.get("reusedCaseIds", [])
        if not isinstance(reused, list) or (
            reused
            and (
                source.kind != "function"
                or actions is not None
                or not function_review
                or any(
                    not isinstance(k, str) or function_review.get("history:" + k) != "confirm"
                    for k in reused
                )
                or len(set(reused)) != len(reused)
            )
        ):
            raise ErrBadRequest()
        if actions is not None:
            if (
                not isinstance(actions, dict)
                or not actions
                or source.kind != "function"
                or not function_review
                or any(
                    action not in ("modify", "invalidate", "reuse")
                    or function_review.get("history:" + k) != "confirm"
                    for k, action in actions.items()
                )
                or ids != sorted(k for k, v in actions.items() if v != "reuse")
            ):
                raise ErrBadRequest()
        if (
            change.get("targetType") != expected_type
            or not isinstance(identifier, str)
            or not identifier
            or identifier in seen_targets
            or (source.kind != "function" and identifier != target_id)
            or not isinstance(ids, list)
            or (not ids and not actions and not reused)
            or any(not isinstance(item, str) or not item for item in ids)
            or len(set(ids)) != len(ids)
        ):
            raise ErrBadRequest()
        seen_targets.add(identifier)
        if source.kind == "function":
            target = await session.scalar(
                select(FunctionTestSuite)
                .where(
                    FunctionTestSuite.suite_id == identifier,
                    FunctionTestSuite.requirement_id == source.requirement_id
                    if actions is None
                    else FunctionTestSuite.requirement_id.in_(
                        select(Requirement.requirement_id)
                        .join(Sprint, Sprint.sprint_id == Requirement.sprint_id)
                        .where(
                            Sprint.project_id
                            == select(Sprint.project_id)
                            .join(Requirement, Requirement.sprint_id == Sprint.sprint_id)
                            .where(Requirement.requirement_id == source.requirement_id)
                            .scalar_subquery()
                        )
                    ),
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            case_model: Any = FunctionTestCase
            parent = FunctionTestCase.suite_id
        elif source.kind == "api":
            target = await session.scalar(
                select(ApiCollection)
                .where(
                    ApiCollection.collection_id == identifier,
                    ApiCollection.requirement_id == source.requirement_id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            case_model = ApiCase
            parent = ApiCase.collection_id
        elif source.kind == "perf":
            from testing_agent.models.perf_case import PerfCase
            from testing_agent.repositories.perf_candidate_import import lock_performance_target

            target, _ = await lock_performance_target(session, source.requirement_id, identifier)
            case_model = PerfCase
            parent = PerfCase.suite_id
        else:
            target = await session.scalar(
                select(Project)
                .join(Sprint)
                .join(Requirement)
                .where(
                    Project.project_id == identifier,
                    Requirement.requirement_id == source.requirement_id,
                )
                .with_for_update()
            )
            case_model = UiTestCase
            parent = UiTestCase.project_id
        if target is None:
            raise ErrBadRequest()
        if set(ids).intersection(reused):
            raise ErrBadRequest()
        checked_ids = list(actions) if actions else ids + reused
        actual = set(
            (
                await session.scalars(
                    select(case_model.case_id)
                    .where(parent == identifier, case_model.case_id.in_(checked_ids))
                    .with_for_update()
                )
            ).all()
        )
        if actual != set(checked_ids):
            raise ErrBadRequest()
        count = await session.scalar(
            select(func.count())
            .select_from(case_model)
            .where(parent == identifier)
            .with_for_update()
        )
        if count is None or count < len(ids):
            raise ErrBadRequest()
        item_evidence = deepcopy(evidence)
        if reused:
            item_evidence["reusedCaseIds"] = reused
        if actions:
            item_evidence["historyActions"] = dict(actions)
        case_sources = change.get("apiMatchCaseSources")
        if case_sources is not None:
            if not isinstance(case_sources, dict) or set(case_sources) != set(ids):
                raise ErrBadRequest()
            item_evidence["apiMatchCaseSources"] = case_sources
            sidecar = (source.context or {}).get("apiMatchCaseSources") or {}
            item_evidence["apiMatchCoverageGaps"] = deepcopy(sidecar.get("coverageGaps", []))
        record = AiGenerateImport(
            import_id=f"gi-{uuid4().hex}",
            request_id=request.request_id,
            source_kind="current",
            requirement_id=source.requirement_id,
            task_id=source.task_id,
            kind=source.kind,
            stage=source.stage,
            source_attempt_id=source.source_attempt_id,
            source_candidate_id=source.candidate_id,
            source_snapshot_id=source.snapshot_id,
            source_content_token=source.content_token,
            content=source.content,
            format=source.format,
            content_hash=source.content_hash,
            basis_hash=source.basis_hash,
            lineage_hash=source.full_lineage_hash,
            source_manifest_json=deepcopy(source.source_manifest),
            source_snapshot_json=item_evidence,
            reviewer_user_id=source.confirmed_by,
            reviewed_at=source.confirmed_at,
            review_comment=source.review_comment,
            target_type=expected_type,
            target_id=identifier,
            changed_case_ids_json=sorted(ids),
            target_case_count=count,
            mixed_source=count > len(ids),
            imported_by=actor_id,
            imported_at=now,
        )
        session.add(record)
        if source.kind != "ui" and not actions and ids:
            target.effective_import_id = record.import_id
        records.append(import_record_view(record))
        changed_ids.update(cast(list[str], ids))
    await session.flush()
    result = {"imported": True, "importRecords": records, "changedCaseIds": sorted(changed_ids)}
    request.result_json = deepcopy(result)
    request.completed_at = now
    await session.flush()
    return result
