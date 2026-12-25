"""Verify all four kinds of selected changes against the adopted function candidate."""

# transaction-bound: keep the source and original case locks until the unified import commits.
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from testing_agent.core.errors import AppError, ErrBadRequest, dynamic_error
from testing_agent.domain.generation_import_source import CurrentImportSource
from testing_agent.repositories.function_history_changes import lock_history_cases
from testing_agent.services.ai_task_access import CandidateImportContext
from testing_agent.services.generation_artifact_validation import (
    validate_detailed_history,
)
from testing_agent.services.historical_test_case_inputs import freeze_historical_case


async def selected_function_changes(
    service: CandidateImportContext,
    source: CurrentImportSource,
    selected_function_keys: list[str] | None,
    cases: list[dict[str, Any]],
    sprint_id: str,
    *,
    preview_only: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    history = (source.source_snapshot.get("config") or {}).get("historyCasePlanning")
    findings = []
    if history and (
        "currentCases" in history or history["verification"].get("schemaVersion") == "0.3"
    ):
        findings = [
            item
            for item in validate_detailed_history(source.content, history, editing=True)
            if item.get("original") and item["decision"] != "needs_confirmation"
        ]
    already_imported = set(source.imported_function_keys)
    new_keys = {f"new:{i}" for i in range(len(cases))}
    if selected_function_keys is None:
        if findings:
            raise dynamic_error(ErrBadRequest, "请选择要导入的用例变更")
        selected_keys = new_keys - already_imported
        if not selected_keys:
            raise AppError(409, "该版本全部用例已导入，请刷新查看", 409)
    else:
        valid_keys = new_keys | {"history:" + f["caseId"] for f in findings}
        selected_keys = set(selected_function_keys)
        if (
            not selected_keys
            or len(selected_keys) != len(selected_function_keys)
            or not selected_keys <= valid_keys
        ):
            raise dynamic_error(ErrBadRequest, "导入选择包含无效或重复条目")
        if selected_keys & already_imported:
            raise AppError(409, "部分用例已导入，请刷新后重新选择", 409)

    selected = [case for i, case in enumerate(cases) if f"new:{i}" in selected_keys]
    accepted = {f["caseId"]: f for f in findings if "history:" + f["caseId"] in selected_keys}
    if not accepted:
        return selected, [], sorted(selected_keys)
    sprint = await service.repository.get_sprint(sprint_id)
    if sprint is None:
        raise ErrBadRequest()
    targets = await lock_history_cases(service.repository.session, sprint.project_id, set(accepted))
    changes: dict[str, dict[str, str]] = defaultdict(dict)
    reused: dict[str, list[str]] = defaultdict(list)
    for key, entry in accepted.items():
        if key not in targets:
            raise AppError(409, "历史用例已移除或不在当前项目，请重新核验", 409)
        case, rid = targets[key]
        if (
            (rid == source.requirement_id) != (entry.get("origin") == "current")
            or case.invalidated_at
            or freeze_historical_case(case, rid) != entry["original"]
        ):
            raise AppError(409, "历史用例已变化或失效，请重新核验后再入库", 409)
        decision = entry["decision"]
        if rid == source.requirement_id:
            reused[case.suite_id].append(key)
            continue
        changes[case.suite_id][key] = decision
        if preview_only:
            continue
        if decision == "modify":
            draft = entry["draft"]
            case.module = draft["module"].strip()
            case.title = draft["title"].strip()
            case.content_json = {"preconditions": draft["preconditions"], "steps": draft["steps"]}
        elif decision == "invalidate":
            case.invalidated_at = datetime.now(UTC)
    historical = [
        {
            "targetType": "function_suite",
            "targetId": suite,
            "changedCaseIds": sorted(k for k, v in actions.items() if v != "reuse"),
            "historyActions": dict(actions),
        }
        for suite, actions in changes.items()
    ] + [
        {
            "targetType": "function_suite",
            "targetId": suite,
            "changedCaseIds": [],
            "reusedCaseIds": sorted(ids),
        }
        for suite, ids in reused.items()
    ]
    return selected, historical, sorted(selected_keys)
