from __future__ import annotations

import json
from collections import defaultdict
from typing import TYPE_CHECKING, Any

from testing_agent.core.errors import ErrBadRequest, ErrNotFound
from testing_agent.core.sid import new_id
from testing_agent.domain.ui_coverage import function_case_sync_hash
from testing_agent.models import UiCaseFunctionLink, UiTestCase
from testing_agent.repositories.ui_test_case import UiTestCaseRepository
from testing_agent.repositories.ui_test_suite import UiTestSuiteRepository
from testing_agent.services.import_payload import parse_import_payload
from testing_agent.services.ui_test_case import validate_ui_import_payload
from testing_agent.services.ui_test_suite import append_suite_items

if TYPE_CHECKING:
    from testing_agent.domain.generation_import_source import CurrentImportSource
    from testing_agent.services.ai_task_access import CandidateImportContext


def normalized_case_name(name: Any) -> str:
    return str(name or "").strip().casefold()


def apply_generated_case(case: UiTestCase, item: dict[str, Any]) -> None:
    case.name = item["name"]
    case.steps_json = item["stepsJson"]
    case.invalidated_at = None


def frozen_ui_items(
    source: CurrentImportSource, selected: list[str] | None
) -> list[dict[str, Any]]:
    snapshot = source.source_snapshot
    frozen = snapshot.get("source") or {}
    recorded = (snapshot.get("config") or {}).get("uiRecordedCases")
    design = {} if recorded is not None else (snapshot.get("config") or {}).get("uiDesign") or {}
    if isinstance(design, str):
        design = json.loads(design)
    functions = {fc["caseId"]: fc for fc in frozen.get("functionalCases", [])}
    repo = frozen.get("sourceRepository") or {}
    binding: dict[str, Any] = next(iter(frozen.get("bindings") or []), {})
    repository_id = (
        repo.get("softwareRepositoryId")
        or binding.get("softwareRepositoryId")
        or binding.get("bindingId")
        or repo.get("bindingId")
    )
    scenarios: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if recorded is not None:
        repository_id = (recorded.get("sourceRepository") or {}).get("softwareRepositoryId")
        for scenario in recorded["cases"]:
            if (
                scenario.get("status") in {"verified", "partial"}
                and (scenario.get("replay") or {}).get("status") == "success"
            ):
                scenarios[normalized_case_name(scenario["name"])].append(scenario)
    for scenario in design.get("cases", []):
        if scenario.get("coverage") in ("full", "partial"):
            scenarios[normalized_case_name(scenario.get("name"))].append(scenario)
    if recorded is not None and not scenarios and selected is None:
        return []
    items = validate_ui_import_payload(parse_import_payload(source.content))
    if selected is not None and (
        not selected
        or len(set(selected)) != len(selected)
        or not set(selected) <= {item["name"] for item in items}
    ):
        raise ErrBadRequest()
    names = set()
    result = []
    for item in items:
        name = normalized_case_name(item["name"])
        if recorded is not None and not scenarios[name]:
            continue
        if name in names:
            raise ErrBadRequest()
        names.add(name)
        if selected is not None and item["name"] not in selected:
            continue
        bindings = []
        module = ""
        for scenario in scenarios[name]:
            if recorded is not None:
                key = scenario["functionCaseId"]
                title = scenario["functionCaseTitle"]
                module = module or scenario.get("module") or ""
            else:
                key = scenario["caseId"]
                if key not in functions:
                    raise ErrBadRequest()
                fc = functions[key]
                title = fc["title"]
                module = module or fc.get("module") or ""
            limits = scenario.get("limitations") or []
            text = limits if isinstance(limits, str) else "；".join(str(entry) for entry in limits)
            if len(text) > 1000:
                raise ErrBadRequest()
            bindings.append(
                dict(
                    functionCaseId=key,
                    functionCaseTitle=title,
                    coverage=scenario["coverage"],
                    limitations=text,
                )
            )
        result.append(
            dict(
                name=item["name"],
                module=module,
                stepsJson=item["stepsJson"],
                softwareRepositoryId=repository_id,
                bindings=bindings,
            )
        )
    return result


async def import_ui_run(
    service: CandidateImportContext,
    source: CurrentImportSource,
    project_id: str,
    confirm_overwrite: bool,
    user_id: str,
    *,
    preview_only: bool = False,
    selected_case_names: list[str] | None = None,
    append_to_suite_id: str | None = None,
) -> dict[str, Any]:
    await service.ensure_requirement_access(user_id, source.requirement_id, action="execute")
    repository = UiTestCaseRepository(service.repository.session)
    suites = UiTestSuiteRepository(service.repository.session)
    if append_to_suite_id:
        suite = await suites.lock_suite(append_to_suite_id)
        if suite is None or suite.project_id != project_id:
            raise ErrNotFound()
    items = frozen_ui_items(source, selected_case_names)
    if not items:
        raise ErrBadRequest()
    repo_id = items[0]["softwareRepositoryId"]
    if repo_id and not await repository.validate_repository(project_id, repo_id):
        raise ErrNotFound()
    ids = {b["functionCaseId"] for item in items for b in item["bindings"]}
    functions = await repository.functions(project_id, list(ids)) if ids else {}
    if ids != functions.keys():
        raise ErrNotFound()
    rows = await service.repository.list_ui_cases(project_id)
    existing = {normalized_case_name(row.name): row for row in rows}
    if len(existing) != len(rows):
        raise ErrBadRequest()
    conflicts = []
    preview = []
    for item in items:
        key = normalized_case_name(item["name"])
        old = existing.get(key)
        preview.append(
            {
                **{k: v for k, v in item.items() if k != "stepsJson"},
                "stepCount": len(item["stepsJson"]),
                "conflictCaseId": old.case_id if old else None,
            }
        )
        if old:
            conflicts.append(
                dict(
                    normalizedName=key,
                    existingCase=dict(
                        name=old.name,
                        stepsJson=old.steps_json,
                        invalidatedAt=old.invalidated_at.isoformat()
                        if old.invalidated_at
                        else None,
                    ),
                    generatedCase=item,
                )
            )
    if preview_only or (conflicts and not confirm_overwrite):
        return dict(
            requiresConfirmation=bool(conflicts),
            conflicts=conflicts,
            importChanges=[],
            uiImportItems=preview,
        )
    changed = []
    for item in items:
        target = existing.get(normalized_case_name(item["name"]))
        if target is None:
            target = UiTestCase(case_id=new_id(), project_id=project_id)
            repository.add(target)
        apply_generated_case(target, item)
        target.requirement_id = source.requirement_id
        target.module = item["module"]
        target.software_repository_id = repo_id
        changed.append(target.case_id)
    await repository.flush()
    links = {(row.ui_case_id, row.function_case_id): row for row in await repository.links(changed)}
    for case_id, item in zip(changed, items, strict=True):
        for binding in item["bindings"]:
            key = binding["functionCaseId"]
            link = links.pop((case_id, key), None)
            if link is not None and link.source == "manual":
                continue
            if link is None:
                link = UiCaseFunctionLink(
                    link_id=new_id(),
                    project_id=project_id,
                    ui_case_id=case_id,
                    function_case_id=key,
                    source="generated",
                )
                repository.add(link)
            link.coverage = binding["coverage"]
            link.limitations = binding["limitations"]
            link.synced_function_hash = function_case_sync_hash(functions[key])
            link.reviewed_at = None
    for stale in links.values():
        if stale.source == "generated":
            await repository.session.delete(stale)
    if append_to_suite_id:
        await append_suite_items(suites, append_to_suite_id, changed)
    await repository.flush()
    return dict(
        requiresConfirmation=False,
        conflicts=[],
        importChanges=[
            dict(targetType="ui_case_library", targetId=project_id, changedCaseIds=changed)
        ],
    )
