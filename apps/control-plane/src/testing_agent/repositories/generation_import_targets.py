"""Lock and fingerprint formal import targets without returning their contents."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.errors import ErrBadRequest, dynamic_error
from testing_agent.domain.generation_source_closure import SourceClosureError
from testing_agent.domain.request_identity import request_signature
from testing_agent.models import Sprint, UiCaseFunctionLink, UiTestSuite
from testing_agent.models.api_assert_rule import ApiAssertRule
from testing_agent.models.api_case import ApiCase
from testing_agent.models.api_collection import ApiCollection
from testing_agent.models.api_extract_rule import ApiExtractRule
from testing_agent.models.function_test_case import FunctionTestCase
from testing_agent.models.function_test_suite import FunctionTestSuite
from testing_agent.models.requirement import Requirement
from testing_agent.models.ui_test_case import UiTestCase
from testing_agent.schemas.requirement_design import DesignKind


@dataclass(frozen=True)
class ImportTargetState:
    requirement_id: str
    kind: DesignKind
    target_id: str
    fingerprint: str


def _row(row: Any) -> dict[str, Any]:
    """Include all persisted columns so new conflict-relevant fields fail closed."""
    result = {}
    for column in row.__table__.columns:
        value = getattr(row, column.key)
        result[column.key] = value.isoformat() if isinstance(value, (datetime, date)) else value
    return result


async def lock_import_target_state(
    session: AsyncSession,
    *,
    requirement_id: str,
    kind: DesignKind,
    target_id: str,
    perf_files: dict[str, str] | None = None,
    selected_function_keys: list[str] | None = None,
    selected_case_names: list[str] | None = None,
    append_to_suite_id: str | None = None,
) -> ImportTargetState:
    """Lock every affected target and return its opaque deterministic fingerprint.

    The authorized caller must lock the project and sprint before this function.
    Functional imports can create or change several module suites, so their
    target is the entire requirement and ``target_id`` must be empty.
    UI imports target the owning project. Locks remain owned by the transaction.
    """
    requirement = await session.scalar(
        select(Requirement)
        .where(Requirement.requirement_id == requirement_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if selected_function_keys is not None:
        if kind != "function":
            raise SourceClosureError("source_conflict")
        if len(set(selected_function_keys)) != len(selected_function_keys):
            raise dynamic_error(ErrBadRequest, "导入选择包含重复条目")
    if kind != "ui" and (selected_case_names is not None or append_to_suite_id is not None):
        raise SourceClosureError("source_conflict")
    if perf_files and kind != "perf":
        raise SourceClosureError("source_conflict")
    if requirement is None:
        raise SourceClosureError("source_unknown")
    tables: dict[str, list[dict[str, Any]]] = {}
    if kind == "function":
        if target_id:
            raise SourceClosureError("source_conflict")
        suites = (
            await session.scalars(
                select(FunctionTestSuite)
                .where(FunctionTestSuite.requirement_id == requirement_id)
                .order_by(FunctionTestSuite.suite_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).all()
        suite_ids = [item.suite_id for item in suites]
        function_cases = (
            await session.scalars(
                select(FunctionTestCase)
                .where(FunctionTestCase.suite_id.in_(suite_ids))
                .order_by(FunctionTestCase.suite_id, FunctionTestCase.case_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).all()
        tables = {
            "suites": [_row(item) for item in suites],
            "cases": [_row(item) for item in function_cases],
        }
    elif kind == "api":
        target = await session.scalar(
            select(ApiCollection)
            .where(
                ApiCollection.requirement_id == requirement_id,
                ApiCollection.collection_id == target_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if target is None:
            raise SourceClosureError("source_unknown")
        api_cases = (
            await session.scalars(
                select(ApiCase)
                .where(ApiCase.collection_id == target_id)
                .order_by(ApiCase.case_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).all()
        case_ids = [item.case_id for item in api_cases]
        extracts = (
            await session.scalars(
                select(ApiExtractRule)
                .where(ApiExtractRule.case_id.in_(case_ids))
                .order_by(ApiExtractRule.case_id, ApiExtractRule.extract_rule_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).all()
        assertions = (
            await session.scalars(
                select(ApiAssertRule)
                .where(ApiAssertRule.case_id.in_(case_ids))
                .order_by(ApiAssertRule.case_id, ApiAssertRule.assert_rule_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).all()
        tables = {
            "target": [_row(target)],
            "cases": [_row(item) for item in api_cases],
            "extractRules": [_row(item) for item in extracts],
            "assertRules": [_row(item) for item in assertions],
        }
    elif kind == "perf":
        from testing_agent.repositories.perf_candidate_import import lock_performance_target

        perf_suite, perf_cases = await lock_performance_target(session, requirement_id, target_id)
        tables = {"target": [_row(perf_suite)], "cases": [_row(item) for item in perf_cases]}
        if perf_files:
            tables["perfFiles"] = [dict(sorted(perf_files.items()))]
    elif kind == "ui":
        project_id = await session.scalar(
            select(Sprint.project_id)
            .where(Sprint.sprint_id == requirement.sprint_id)
            .with_for_update()
        )
        if not project_id:
            raise SourceClosureError("source_unknown")
        target_id = project_id
        if append_to_suite_id:
            suite = await session.scalar(
                select(UiTestSuite)
                .where(
                    UiTestSuite.project_id == project_id, UiTestSuite.suite_id == append_to_suite_id
                )
                .with_for_update()
            )
            if suite is None:
                raise SourceClosureError("source_unknown")
        ui_cases = await session.scalars(
            select(UiTestCase)
            .where(UiTestCase.project_id == project_id)
            .order_by(UiTestCase.case_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        links = await session.scalars(
            select(UiCaseFunctionLink)
            .where(UiCaseFunctionLink.project_id == project_id)
            .order_by(UiCaseFunctionLink.link_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        tables = {
            "cases": [_row(item) for item in ui_cases],
            "links": [_row(link) for link in links],
            "selection": [{"names": selected_case_names, "suite": append_to_suite_id}],
        }
    else:
        raise SourceClosureError("source_unknown")
    fingerprint = request_signature(
        "generation-import-target-v1",
        {"requirementId": requirement_id, "kind": kind, "targetId": target_id, "tables": tables},
    )
    return ImportTargetState(requirement_id, kind, target_id, fingerprint)
