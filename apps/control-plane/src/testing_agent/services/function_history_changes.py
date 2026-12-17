"""Verify all four kinds of reviewed changes against the adopted function candidate."""

# transaction-bound: keep the source and original case locks until the unified import commits.
from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from testing_agent.core.errors import AppError, ErrBadRequest, dynamic_error
from testing_agent.domain.generation_import_source import CurrentImportSource
from testing_agent.repositories.function_history_changes import imported_review, lock_history_cases
from testing_agent.services.ai_task_access import CandidateImportContext
from testing_agent.services.generation_artifact_validation import (
    validate_detailed_history,
)
from testing_agent.services.historical_test_case_inputs import freeze_historical_case


async def reviewed_changes(
    service: CandidateImportContext,
    source: CurrentImportSource,
    review: Mapping[str, str] | None,
    cases: list[dict[str, Any]],
    sprint_id: str,
    *,
    preview_only: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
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
    session = service.repository.session
    if await imported_review(session, source.requirement_id, source.candidate_id):
        raise AppError(409, "该版本已入库，请刷新查看处理结果", 409)
    if not findings and review is None:
        return cases, []
    keys = {f"new:{i}" for i in range(len(cases))} | {"history:" + f["caseId"] for f in findings}
    if not review or set(review) != keys or "confirm" not in review.values():
        raise dynamic_error(ErrBadRequest, "请逐条确认或拒绝变更，并至少确认一项")
    accepted = {f["caseId"]: f for f in findings if review["history:" + f["caseId"]] == "confirm"}
    selected = [case for i, case in enumerate(cases) if review[f"new:{i}"] == "confirm"]
    if not accepted:
        return selected, []
    sprint = await service.repository.get_sprint(sprint_id)
    if sprint is None:
        raise ErrBadRequest()
    targets = await lock_history_cases(session, sprint.project_id, set(accepted))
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
    return selected, [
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
