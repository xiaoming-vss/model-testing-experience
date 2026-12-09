"""Versioned selections and relevance rules for the interface configuration stage."""

from typing import Any, Literal

from pydantic import Field

from testing_agent.domain.api_interface_match import direct_matches
from testing_agent.domain.generation_root_fingerprints import fingerprint_root_input
from testing_agent.schemas.api_dependency_graph import (
    DependencyGraph,
    GraphValidation,
    ScenarioCollectionItem,
    ScenarioGap,
)
from testing_agent.schemas.api_interface_config import (
    InterfaceConfigMatchReport,
    MatchReportAction,
    MatchReportCandidate,
    MatchReportCoverage,
    MatchReportField,
    MatchReportMaterial,
    MatchReportQuote,
)
from testing_agent.schemas.generation_candidates import CandidateContract, Identifier

CONFIG_VERSION: Literal["api_interface_config/1.0"] = "api_interface_config/1.0"
Fit = Literal["direct", "semantic", "possible"]
CONFIG_RUN = "apiInterfaceConfigRun"
CONFIG_REF = "apiInterfaceConfigRef"


class InterfaceConfigSelection(CandidateContract):
    schema_version: Literal["api_interface_config/1.0"] = CONFIG_VERSION
    interface_ids: list[Identifier] = Field(default_factory=list)
    sources: dict[Identifier, Literal["automatic", "manual"]] = Field(default_factory=dict)
    excluded_interface_ids: list[Identifier] = Field(default_factory=list)
    graph: DependencyGraph | None = Field(default=None, exclude_if=lambda value: value is None)
    validation: GraphValidation | None = Field(default=None, exclude_if=lambda value: value is None)
    plans: dict[str, list[ScenarioCollectionItem]] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    unresolved: dict[str, list[ScenarioGap]] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    removed_steps: dict[str, list[str]] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    removed_dependencies: dict[str, list[str]] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )

    def apply(self, add: list[str], remove: list[str]) -> "InterfaceConfigSelection":
        excluded = set(self.excluded_interface_ids)
        excluded.update(remove)
        excluded.difference_update(add)
        ids = list(
            dict.fromkeys([*(item for item in self.interface_ids if item not in excluded), *add])
        )
        sources = {item: self.sources.get(item, "manual") for item in ids}
        for item in add:
            sources[item] = "manual"
        return self.model_copy(
            update={
                "interface_ids": ids,
                "sources": sources,
                "excluded_interface_ids": sorted(excluded),
            }
        )

    def merge(self, matched: set[str], available: set[str]) -> "InterfaceConfigSelection":
        kept = [item for item in self.interface_ids if item in available]
        added = sorted(matched - set(kept) - set(self.excluded_interface_ids))
        return self.model_copy(
            update={
                "interface_ids": kept + added,
                "sources": {
                    **{item: self.sources[item] for item in kept},
                    **dict.fromkeys(added, "automatic"),
                },
            }
        )


def configuration_scope(task_id: str, requirement_id: str, project_id: str):
    return fingerprint_root_input(
        "api_interface_config_scope",
        {"taskId": task_id, "requirementId": requirement_id, "projectId": project_id},
    )


NON_BUSINESS_DIMENSIONS = {
    "name",
    "path",
    "method",
    "title",
    "名称",
    "路径",
    "方法",
    "标题",
}


def interface_support_by_action(
    result: dict[str, Any], catalog: list[dict[str, Any]]
) -> tuple[dict[str, dict[str, Fit]], set[str]]:
    """Map each action to the interfaces its verified evidence supports.

    The value is the interface's support role: ``direct`` for a resolved material
    reference, otherwise the assessment fit (``semantic`` or ``possible``). The
    second value names the actions whose material reference did not close, either
    because the Worker reported ``direct_reference_unresolved`` or because the
    reference did not resolve to one library record here.
    """
    evidence = {item["evidenceId"]: item for item in result["evidence"]}
    actions = {
        action["actionId"]: action
        for scenario in result["scenarios"]
        for action in scenario["actions"]
    }
    support: dict[str, dict[str, Fit]] = {}
    unresolved_actions: set[str] = set()
    for match in result["actionMatches"]:
        action = actions[match["actionId"]]
        found = support.setdefault(match["actionId"], {})
        if any(gap["code"] == "direct_reference_unresolved" for gap in match["unresolved"]):
            # The Worker may have removed an out-of-scope reference from the returned action.
            unresolved_actions.add(match["actionId"])
            continue
        direct = direct_matches(action, evidence, catalog) or set()
        if action["references"] and len(direct) != 1:
            # The Worker resolves references by method and path only; the original text
            # must also carry them before this library record can be called direct.
            unresolved_actions.add(match["actionId"])
            continue
        for assessment in match["assessments"]:
            identifier = assessment["candidateRef"]["interfaceId"]
            differences = assessment["differences"]
            if assessment["fit"] == "conflict" or any(
                row["judgment"] == "conflicts" for row in differences
            ):
                continue
            if direct:
                if identifier in direct:
                    found[identifier] = "direct"
                continue
            if assessment["fit"] not in {"semantic", "possible"}:
                continue
            has_material = any(
                evidence[key]["sourceBlockId"] in action["sourceBlockIds"]
                for key in assessment["evidenceIds"]
            )
            has_business_evidence = any(
                row["judgment"] in {"supports", "matches"}
                and row["dimension"].casefold() not in NON_BUSINESS_DIMENSIONS
                for row in differences
            )
            if has_material and has_business_evidence:
                found[identifier] = assessment["fit"]
    return support, unresolved_actions


REPORT_FIELD_LIMIT = 6
REPORT_QUOTE_LIMIT = 3
REPORT_CANDIDATE_LIMIT = 8
REPORT_MATERIAL_LIMIT = 2
FIT_RANK = {"direct": 0, "semantic": 1, "possible": 2}


def _report_fields(assessment: dict[str, Any]) -> list[MatchReportField]:
    """Return only the field differences the summary proved.

    ``unknown`` says the summary could not verify that field, so it is not field
    evidence for the hit and is counted by ``_unverified_fields`` instead.
    """
    fields: list[MatchReportField] = []
    for row in assessment.get("differences") or []:
        if row.get("judgment") not in {"supports", "matches"}:
            continue
        fields.append(
            MatchReportField(
                dimension=row.get("dimension", ""),
                field_path=row.get("fieldPath"),
                note=row.get("note", ""),
                judgment=row["judgment"],
            )
        )
        if len(fields) >= REPORT_FIELD_LIMIT:
            break
    return fields


def _unverified_fields(assessment: dict[str, Any]) -> int:
    return sum(1 for row in assessment.get("differences") or [] if row.get("judgment") == "unknown")


def _report_quotes(
    evidence_ids: list[str], evidence: dict[str, dict[str, Any]]
) -> list[MatchReportQuote]:
    quotes: list[MatchReportQuote] = []
    seen: set[tuple[str, str]] = set()
    for evidence_id in evidence_ids:
        item = evidence.get(evidence_id)
        if item is None:
            continue
        key = (item.get("locator", ""), item["quote"])
        if key in seen:
            continue
        seen.add(key)
        quotes.append(MatchReportQuote(locator=item.get("locator", ""), quote=item["quote"]))
        if len(quotes) >= REPORT_QUOTE_LIMIT:
            break
    return quotes


def _report_material(
    action: dict[str, Any], gaps: list[dict[str, Any]], evidence: dict[str, dict[str, Any]]
) -> list[MatchReportMaterial]:
    """Point the action back to the frozen material that describes it."""
    blocks = set(action.get("sourceBlockIds") or [])
    ids: list[str] = []
    for gap in gaps:
        ids.extend(gap.get("evidenceIds") or [])
    ids.extend(row["evidenceId"] for row in action.get("references") or [])
    ids.extend((action.get("stateTransition") or {}).get("evidenceIds") or [])
    candidates = [evidence[key] for key in ids if key in evidence]
    if not candidates:
        candidates = [item for item in evidence.values() if item["sourceBlockId"] in blocks]
    material: list[MatchReportMaterial] = []
    seen: set[tuple[str, str]] = set()
    for item in candidates:
        if item["sourceBlockId"] not in blocks:
            continue
        key = (item["sourceBlockId"], item["quote"])
        if key in seen:
            continue
        seen.add(key)
        material.append(
            MatchReportMaterial(
                source_block_id=item["sourceBlockId"],
                locator=item.get("locator", ""),
                quote=item["quote"],
            )
        )
        if len(material) >= REPORT_MATERIAL_LIMIT:
            break
    return material


def _report_version_changed(
    item: dict[str, Any], assessment: dict[str, Any], catalog_row: dict[str, Any]
) -> bool:
    version = (assessment.get("candidateRef") or {}).get("recordVersion")
    if version is not None and item.get("record_version") not in (None, version):
        return True
    digest = catalog_row.get("definitionDigest")
    return bool(digest and item.get("definition_digest") not in (None, digest))


def _report_same_definition(item: dict[str, Any], catalog_row: dict[str, Any]) -> bool:
    return item.get("record_version") == catalog_row.get("recordVersion") and item.get(
        "definition_digest"
    ) == catalog_row.get("definitionDigest")


def _report_reason(
    gaps: list[dict[str, Any]],
    roles: dict[str, Fit],
    coverage: list[MatchReportCoverage],
    excluded: set[str],
    items: dict[str, dict[str, Any]],
    assessments: list[dict[str, Any]],
    reference_unresolved: bool,
) -> tuple[str | None, str | None]:
    """Explain an uncovered action from the live selection before Worker codes.

    ``not_selected``/``excluded``/``interface_unavailable`` describe the current
    selection, so they decide before the Worker codes of the frozen match; a
    truncated comparison must not hide that the covering interface was removed or
    never selected. ``unmatched`` only remains for actions whose material names no
    reference at all, because the other reasons would send the user to rewrite
    material that does name an interface.
    """
    if coverage:
        return None, None
    available = [
        identifier for identifier in roles if (items.get(identifier) or {}).get("available")
    ]
    if any(identifier not in excluded for identifier in available):
        return "not_selected", "检索到可用接口，但都不在当前配置选集里。"
    if available:
        return "excluded", "命中的接口已从配置中移除，可在图上「＋添加接口」补回后重新覆盖该动作。"
    if roles:
        return "interface_unavailable", "命中的接口已不可用，需要恢复定义或补选替代接口。"
    codes = {gap["code"] for gap in gaps}
    if "direct_reference_unresolved" in codes:
        return "direct_reference_unresolved", "材料引用的接口在接口库中不存在，引用无法闭合。"
    if reference_unresolved:
        return (
            "direct_reference_unresolved",
            "材料引用的接口未在接口库中唯一闭合，无法确定引用目标。",
        )
    if codes & {"repository_search_incomplete", "limit_reached"}:
        # Truncation stops the comparison but the other Worker gap still names the real reason.
        specific = next(
            (gap["detail"] for gap in gaps if gap["code"] != "limit_reached" and gap.get("detail")),
            None,
        )
        parts: list[str] = []
        if specific:
            parts.append(specific if specific.endswith(("。", "！", "？")) else f"{specific}。")
        partial = sum(1 for row in assessments if row.get("fit") in {"semantic", "possible"})
        if partial:
            parts.append(
                f"另有 {partial} 条候选评估证据不足，可在图上「＋添加接口」人工确认后补选。"
            )
        if parts:
            return "search_incomplete", "".join(parts)
        return "search_incomplete", (
            "冻结范围内的仓库目录未完成检索，比较范围不完整。"
            if "repository_search_incomplete" in codes
            else "该动作的候选超过单次比较上限，比较范围不完整。"
        )
    return "unmatched", "材料只描述了动作，没有给出可核对的接口或路径。"


def match_report(
    result: dict[str, Any],
    catalog: list[dict[str, Any]],
    interface_ids: list[str],
    excluded_ids: list[str],
    items: dict[str, dict[str, Any]],
    support: dict[str, dict[str, Fit]],
    unresolved_actions: set[str],
) -> InterfaceConfigMatchReport:
    """Recompute action coverage from frozen match evidence and a live selection.

    ``items`` maps interface IDs to ``available``, ``record_version`` and
    ``definition_digest`` for both selected and candidate interfaces. ``support``
    and ``unresolved_actions`` are the caller's ``interface_support_by_action``
    results, reused here so one request derives the support roles only once.
    """
    evidence = {item["evidenceId"]: item for item in result["evidence"]}
    catalog_by_id = {row["interfaceId"]: row for row in catalog}
    matches = {match["actionId"]: match for match in result["actionMatches"]}
    assessments = {
        (match["actionId"], assessment["candidateRef"]["interfaceId"]): assessment
        for match in result["actionMatches"]
        for assessment in match["assessments"]
    }
    scenario_gaps = [gap for gap in result.get("coverageGaps") or [] if gap.get("actionId")]
    excluded = set(excluded_ids)
    selected = set(interface_ids)
    actions: list[MatchReportAction] = []
    for scenario in result["scenarios"]:
        for action in sorted(scenario["actions"], key=lambda row: row["order"]):
            action_id = action["actionId"]
            match = matches.get(action_id) or {"unresolved": [], "assessments": []}
            gaps = [
                *(match.get("unresolved") or []),
                *[gap for gap in scenario_gaps if gap.get("actionId") == action_id],
            ]
            roles = support.get(action_id) or {}
            coverage: list[MatchReportCoverage] = []
            for identifier in interface_ids:
                role = roles.get(identifier)
                item = items.get(identifier) or {}
                if role is None or not item.get("available"):
                    continue
                assessment = assessments.get((action_id, identifier)) or {}
                coverage.append(
                    MatchReportCoverage(
                        interface_id=identifier,
                        fit=role,
                        version_changed=_report_version_changed(
                            item, assessment, catalog_by_id.get(identifier) or {}
                        ),
                        fields=_report_fields(assessment),
                        unverified_fields=_unverified_fields(assessment),
                        quotes=_report_quotes(list(assessment.get("evidenceIds") or []), evidence),
                    )
                )
            candidates: list[MatchReportCandidate] = []
            ranked = sorted(roles, key=lambda value: (FIT_RANK.get(roles[value], 3), value))
            for identifier in ranked:
                if identifier in selected or identifier in excluded:
                    continue
                row = catalog_by_id.get(identifier)
                item = items.get(identifier) or {}
                if row is None or not item.get("available"):
                    continue
                if not _report_same_definition(item, row):
                    continue
                candidates.append(
                    MatchReportCandidate(
                        interface_id=identifier,
                        name=row.get("name", ""),
                        method=row.get("method", ""),
                        path=row.get("path") or row.get("fullPath", ""),
                        software_repository_name=row.get("softwareRepositoryName", ""),
                        fit=roles[identifier],
                    )
                )
                if len(candidates) >= REPORT_CANDIDATE_LIMIT:
                    break
            reason_code, reason_detail = _report_reason(
                gaps,
                roles,
                coverage,
                excluded,
                items,
                match.get("assessments") or [],
                action_id in unresolved_actions,
            )
            actions.append(
                MatchReportAction(
                    action_id=action_id,
                    order=action["order"],
                    scenario_id=scenario["scenarioId"],
                    scenario_title=scenario["title"],
                    verb=action["verb"],
                    object=action["object"],
                    required=action["required"],
                    material=_report_material(action, gaps, evidence),
                    coverage=coverage,
                    candidates=candidates,
                    reason_code=reason_code,
                    reason_detail=reason_detail,
                )
            )
    return InterfaceConfigMatchReport(actions=actions)
