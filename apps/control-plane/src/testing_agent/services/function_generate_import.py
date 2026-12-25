from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy.exc import IntegrityError

from testing_agent.core.errors import (
    ErrBadRequest,
    ErrFunctionTestSuiteNameAlreadyUse,
    dynamic_error,
)
from testing_agent.core.sid import new_id
from testing_agent.domain.function_case_content import (
    from_legacy,
    legacy_fields,
    set_legacy_content,
)
from testing_agent.domain.function_case_identity import pinned_case_id
from testing_agent.models.function_test_case import FunctionTestCase
from testing_agent.models.function_test_suite import FunctionTestSuite
from testing_agent.services.ai_task_output import (
    generated_function_cases,
    validate_function_candidate_cases,
)
from testing_agent.services.function_history_changes import selected_function_changes

if TYPE_CHECKING:
    from testing_agent.domain.generation_import_source import CurrentImportSource
    from testing_agent.services.ai_task_access import CandidateImportContext


def normalized_case_name(name: Any) -> str:
    return str(name or "").strip().casefold()


def generated_case_comparison(item: dict[str, Any]) -> dict[str, Any]:
    text = legacy_fields(
        from_legacy(item["preconditions"], item["steps"], item["expected_results"])
    )
    return {
        "module": item["module"],
        "title": item["title"],
        "preconditions": text["preconditions"],
        "steps": text["steps"],
        "expectedResults": text["expected_results"],
        "priority": item["priority"],
        "caseType": item["case_type"],
    }


def stored_case_comparison(case: FunctionTestCase) -> dict[str, Any]:
    text = legacy_fields(
        getattr(case, "content_json", None)
        or from_legacy(case.preconditions, case.steps, case.expected_results)
    )
    return {
        "module": case.module,
        "title": case.title,
        "preconditions": text["preconditions"],
        "steps": text["steps"],
        "expectedResults": text["expected_results"],
        "priority": case.priority,
        "caseType": case.case_type,
        "invalidatedAt": case.invalidated_at,
    }


def apply_generated_case(case: FunctionTestCase, item: dict[str, Any]) -> None:
    case.module = item["module"]
    case.title = item["title"]
    set_legacy_content(case, item["preconditions"], item["steps"], item["expected_results"])
    case.priority = item["priority"]
    case.case_type = item["case_type"]
    case.invalidated_at = None


async def import_function_run(
    service: CandidateImportContext,
    source: CurrentImportSource,
    confirm_overwrite: bool,
    user_id: str,
    *,
    preview_only: bool = False,
    selected_function_keys: list[str] | None = None,
) -> dict[str, Any]:
    requirement = await service.ensure_requirement_access(
        user_id, source.requirement_id, action="write"
    )

    raw_cases = generated_function_cases(source.content)
    generated_cases, historical, imported_keys = await selected_function_changes(
        service,
        source,
        selected_function_keys,
        validate_function_candidate_cases(raw_cases),
        requirement.sprint_id,
        preview_only=preview_only,
    )
    if not generated_cases and not historical:
        raise ErrBadRequest()

    suites_by_module: dict[str, FunctionTestSuite | None] = {}
    existing_by_module: dict[str, dict[str, FunctionTestCase]] = {}
    conflicts: list[dict[str, Any]] = []
    current_reuse = {
        row["targetId"]: row["reusedCaseIds"] for row in historical if "reusedCaseIds" in row
    }

    for item in generated_cases:
        module = item["module"]
        normalized_name = normalized_case_name(item["title"])

        if module not in suites_by_module:
            suite = await service.repository.get_function_suite_by_requirement_and_name(
                source.requirement_id, module
            )
            suites_by_module[module] = suite
            existing_cases = (
                await service.repository.list_function_cases(suite.suite_id)
                if suite is not None
                else []
            )
            existing_by_name: dict[str, FunctionTestCase] = {}
            for existing_case in existing_cases:
                existing_name = normalized_case_name(existing_case.title)
                if existing_name in existing_by_name:
                    raise ErrBadRequest()
                existing_by_name[existing_name] = existing_case
            existing_by_module[module] = existing_by_name

        existing = existing_by_module[module].get(normalized_name)
        if existing is not None:
            if existing.case_id in current_reuse.get(existing.suite_id, []):
                raise dynamic_error(
                    ErrBadRequest, "同一正式用例不能同时复用和覆盖，请先调整导入选择"
                )
            conflicts.append(
                {
                    "normalizedName": normalized_name,
                    "existingCase": stored_case_comparison(existing),
                    "generatedCase": generated_case_comparison(item),
                }
            )

    if preview_only or (conflicts and not confirm_overwrite):
        return {
            "requiresConfirmation": bool(conflicts),
            "conflicts": conflicts,
            "importChanges": historical,
        }

    target_ids: list[str] = []
    changed_by_suite: dict[str, set[str]] = {}
    max_order_by_suite: dict[str, int] = {}
    for module, suite in list(suites_by_module.items()):
        if suite is None:
            suite = FunctionTestSuite(
                suite_id=new_id(),
                requirement_id=source.requirement_id,
                name=module,
                description="",
            )
            service.repository.add(suite)
            suites_by_module[module] = suite
        target_ids.append(suite.suite_id)

    # New suites must exist before their cases: the current-read path
    # no longer issues a query that would otherwise trigger autoflush.
    try:
        await service.repository.flush()
    except IntegrityError as exc:
        # Concurrent inserts may collide during autoflush; translate only the
        # suite business key, preserving unrelated database failures.
        if "uk_function_suite_requirement_name" in str(exc.orig) or (
            "UNIQUE constraint failed: function_test_suites.requirement_id, "
            "function_test_suites.name" in str(exc.orig)
        ):
            raise dynamic_error(
                ErrFunctionTestSuiteNameAlreadyUse,
                "该需求下的功能测试集名称已被占用，请检查生成结果的模块名称或刷新后重试",
            ) from exc
        raise

    for item in generated_cases:
        module = item["module"]
        suite = suites_by_module[module]
        if suite is None:
            raise ErrBadRequest()
        existing = existing_by_module[module].get(normalized_case_name(item["title"]))
        if existing is not None:
            apply_generated_case(existing, item)
            changed_by_suite.setdefault(suite.suite_id, set()).add(existing.case_id)
            continue

        max_order = max_order_by_suite.get(suite.suite_id)
        if max_order is None:
            max_order = max(
                (case.order_no for case in existing_by_module[module].values()), default=0
            )
        max_order += 1
        max_order_by_suite[suite.suite_id] = max_order
        new_case = FunctionTestCase(
            # External IDs link evidence inside the candidate only.
            case_id=new_id()
            if "external" in source.source_snapshot
            else await pinned_case_id(service.repository, item["case_id"], for_update=True),
            suite_id=suite.suite_id,
            order_no=max_order,
        )
        apply_generated_case(new_case, item)
        service.repository.add(new_case)
        changed_by_suite.setdefault(suite.suite_id, set()).add(new_case.case_id)

    await service.repository.flush()

    return {
        "requiresConfirmation": False,
        "conflicts": [],
        "importChanges": [row for row in historical if row["targetId"] not in changed_by_suite]
        + [
            {
                "targetType": "function_suite",
                "targetId": target_id,
                **(
                    {"reusedCaseIds": current_reuse[target_id]}
                    if target_id in current_reuse
                    else {}
                ),
                "changedCaseIds": sorted(changed_by_suite.get(target_id, set())),
            }
            for target_id in target_ids
        ],
        "importedKeys": imported_keys,
        "run": {},
    }
