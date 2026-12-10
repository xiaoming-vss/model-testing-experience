"""Versioned selections and relevance rules for the interface configuration stage."""

from typing import Any, Literal

from pydantic import Field

from testing_agent.domain.api_interface_match import (
    capture_direct_matches,
    direct_matches,
    literal_reference_evidence,
)
from testing_agent.domain.generation_root_fingerprints import fingerprint_root_input
from testing_agent.schemas.api_dependency_graph import (
    DependencyGraph,
    GraphValidation,
    ScenarioCollectionItem,
    ScenarioGap,
)
from testing_agent.schemas.api_interface_config import (
    MATCH_EVIDENCE_QUOTE_LIMIT,
    InterfaceConfigMatchReport,
    InterfaceMatchEvidence,
    MatchReportAction,
    MatchReportCandidate,
    MatchReportCandidateStatus,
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
    match_reasons: dict[Identifier, str] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    match_evidence: dict[Identifier, InterfaceMatchEvidence] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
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
                "match_reasons": {
                    item: self.match_reasons[item] for item in ids if item in self.match_reasons
                },
                "match_evidence": {
                    item: self.match_evidence[item]
                    for item in ids
                    if sources[item] == "automatic" and item in self.match_evidence
                },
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
                "match_reasons": {
                    item: self.match_reasons[item] for item in kept if item in self.match_reasons
                },
                "match_evidence": {
                    item: self.match_evidence[item] for item in kept if item in self.match_evidence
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
    result: dict[str, Any],
    catalog: list[dict[str, Any]],
    *,
    capture_repositories: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, dict[str, Fit]], set[str]]:
    """Map each action to the interfaces its verified evidence supports.

    The value is the interface's support role: ``direct`` for a resolved material
    reference, otherwise the assessment fit (``semantic`` or ``possible``). The
    second value names the actions whose material reference did not close, either
    because the Worker reported ``direct_reference_unresolved`` or because the
    reference did not resolve to one library record here.
    """
    evidence = {item["evidenceId"]: item for item in result["evidence"]}
    literal_evidence = (
        literal_reference_evidence(evidence, {row["interfaceId"] for row in catalog})
        if capture_repositories is not None
        else set()
    )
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
        direct = (
            capture_direct_matches(action, evidence, catalog, capture_repositories)
            if capture_repositories is not None
            else direct_matches(action, evidence, catalog)
        ) or set()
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
            if not literal_evidence.isdisjoint(assessment["evidenceIds"]):
                unresolved_actions.add(match["actionId"])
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


def capture_match_details(
    result: dict[str, Any], support: dict[str, dict[str, Fit]], selected: set[str]
) -> tuple[dict[str, str], dict[str, InterfaceMatchEvidence]]:
    """Take the reason and one exact quote from the accepted match for each interface."""
    evidence = {item["evidenceId"]: item for item in result["evidence"]}
    actions = {
        action["actionId"]: action
        for scenario in result["scenarios"]
        for action in scenario["actions"]
    }
    reasons: dict[str, str] = {}
    quotes: dict[str, InterfaceMatchEvidence] = {}
    for match in result["actionMatches"]:
        roles = support[match["actionId"]]
        action = actions[match["actionId"]]
        blocks = set(action["sourceBlockIds"])
        for assessment in match["assessments"]:
            identifier = assessment["candidateRef"]["interfaceId"]
            if identifier not in roles or identifier not in selected or identifier in reasons:
                continue
            reason = next(
                (
                    row["note"].strip()
                    for row in assessment["differences"]
                    if row["judgment"] in {"supports", "matches"} and row["note"].strip()
                ),
                "需求材料明确引用此接口"
                if roles[identifier] == "direct"
                else "接口摘要支持该需求动作",
            )
            reasons[identifier] = reason[:180]
            evidence_ids = (
                [ref["evidenceId"] for ref in action["references"]]
                if roles[identifier] == "direct"
                else assessment["evidenceIds"]
            )
            for key in evidence_ids:
                item = evidence[key]
                if (
                    item["sourceBlockId"] in blocks
                    and len(item["quote"]) <= MATCH_EVIDENCE_QUOTE_LIMIT
                ):
                    quotes[identifier] = InterfaceMatchEvidence(
                        source_block_id=item["sourceBlockId"],
                        locator=item["locator"],
                        quote=item["quote"],
                    )
                    break
    return reasons, quotes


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


CANDIDATE_STATUS_RANK = {"ready": 0, "drifted": 1, "unbound": 2, "needs_choice": 3}


def _report_candidate(
    identifier: str,
    catalog_row: dict[str, Any],
    item: dict[str, Any],
    fit: Fit,
    *,
    assessment_only: bool = False,
    selected: bool = False,
) -> MatchReportCandidate:
    """Describe why a matched or assessed interface cannot cover the action yet.

    ``unbound`` wins because such an interface cannot be added at all; an
    assessment the evidence rule dropped only needs a human decision, and a hit
    whose definition moved after the frozen match is addable but no longer the
    definition the match proved.
    """
    status: MatchReportCandidateStatus
    if not item.get("available"):
        status = "unbound"
    elif assessment_only:
        status = "needs_choice"
    elif not _report_same_definition(item, catalog_row):
        status = "drifted"
    else:
        status = "ready"
    return MatchReportCandidate(
        interface_id=identifier,
        name=catalog_row.get("name", ""),
        method=catalog_row.get("method", ""),
        path=catalog_row.get("path") or catalog_row.get("fullPath", ""),
        software_repository_name=catalog_row.get("softwareRepositoryName", ""),
        fit=fit,
        status=status,
        selected=selected and status == "needs_choice",
        record_version=item.get("record_version") if status != "unbound" else None,
        matched_record_version=catalog_row.get("recordVersion") if status == "drifted" else None,
    )


def _report_hits(
    roles: dict[str, Fit],
    excluded: set[str],
    selected: set[str],
    items: dict[str, dict[str, Any]],
    catalog_by_id: dict[str, dict[str, Any]],
) -> dict[str, list[str]]:
    """Split the matched hits by what the current selection and library say."""
    hits: dict[str, list[str]] = {
        "selectable": [],
        "drifted": [],
        "removed": [],
        "removed_unavailable": [],
        "selected_unavailable": [],
        "unbound": [],
    }
    for identifier in roles:
        item = items.get(identifier) or {}
        if identifier in excluded:
            # An excluded hit is skipped by the candidate loops, so removal must decide
            # before binding: otherwise the reason would name an interface no row shows.
            hits["removed" if item.get("available") else "removed_unavailable"].append(identifier)
        elif not item.get("available"):
            hits["selected_unavailable" if identifier in selected else "unbound"].append(identifier)
        elif _report_same_definition(item, catalog_by_id.get(identifier) or {}):
            hits["selectable"].append(identifier)
        else:
            hits["drifted"].append(identifier)
    return hits


def _report_reason(
    gaps: list[dict[str, Any]],
    hits: dict[str, list[str]],
    coverage: list[MatchReportCoverage],
    candidates: list[MatchReportCandidate],
    reference_unresolved: bool,
) -> tuple[str | None, str | None]:
    """Explain an uncovered action from the live selection before Worker codes.

    ``not_selected``/``version_drift``/``excluded``/``interface_unavailable``/
    ``unbound`` describe the current selection and library, so they decide before
    the Worker codes of the frozen match; a truncated comparison must not hide
    that the covering interface was removed, updated or never selected.
    ``unmatched`` only remains for actions whose material names no reference at
    all, because the other reasons would send the user to rewrite material that
    does name an interface. Insufficient-evidence candidates are listed on the
    action, so the detail only counts what the response actually carries.
    """
    needs_choice = sum(1 for row in candidates if row.status == "needs_choice")

    def finish(code: str, detail: str) -> tuple[str | None, str | None]:
        if needs_choice:
            detail += f"另有 {needs_choice} 条候选评估证据不足，需人工判断。"
        return code, detail

    if coverage:
        return None, None
    if hits["selectable"]:
        return finish("not_selected", "检索到可补选的命中接口，但都不在当前配置选集里。")
    if hits["drifted"]:
        return finish(
            "version_drift",
            "命中的接口定义在匹配后已更新，补选会使用当前定义；请确认变更后是否仍覆盖该动作。",
        )
    if hits["removed"]:
        return finish(
            "excluded", "命中的接口已从配置中移除，可在图上「＋添加接口」补回后重新覆盖该动作。"
        )
    if hits["selected_unavailable"]:
        return finish(
            "interface_unavailable", "当前选集里的命中接口已不可用，需要恢复定义或补选替代接口。"
        )
    if hits["unbound"]:
        return finish("unbound", "命中的接口未绑定到当前仓库或已从接口库移除，无法直接补选。")
    if hits["removed_unavailable"]:
        return finish(
            "excluded",
            "命中的接口已从配置移除，且当前定义不可读；需要先恢复定义或绑定后再补回该动作。",
        )
    codes = {gap["code"] for gap in gaps}
    if "direct_reference_unresolved" in codes:
        return finish(
            "direct_reference_unresolved", "材料引用的接口在接口库中不存在，引用无法闭合。"
        )
    if reference_unresolved:
        return finish(
            "direct_reference_unresolved",
            "材料引用的接口未在接口库中唯一闭合，无法确定引用目标。",
        )
    if codes & {"repository_search_incomplete", "limit_reached"}:
        # Truncation stops the comparison but the other Worker gap still names the real reason.
        specific = next(
            (gap["detail"] for gap in gaps if gap["code"] != "limit_reached" and gap.get("detail")),
            None,
        )
        if specific:
            return finish(
                "search_incomplete",
                specific if specific.endswith(("。", "！", "？")) else f"{specific}。",
            )
        return finish(
            "search_incomplete",
            "冻结范围内的仓库目录未完成检索，比较范围不完整。"
            if "repository_search_incomplete" in codes
            else "该动作的候选超过单次比较上限，比较范围不完整。",
        )
    return finish("unmatched", "材料只描述了动作，没有给出可核对的接口或路径。")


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
    ``definition_digest`` for the selected interfaces, the matched hits and the
    interfaces the frozen assessments named, so every candidate can say whether it
    is still readable in this project. ``support`` and ``unresolved_actions`` are
    the caller's ``interface_support_by_action`` results, reused here so one
    request derives the support roles only once.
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
                if row is None:
                    continue
                candidates.append(
                    _report_candidate(
                        identifier, row, items.get(identifier) or {}, roles[identifier]
                    )
                )
            # Assessments the evidence rule dropped are still the Worker's reading of
            # the material, so list them instead of only counting them in the detail.
            # The Worker's overall ``conflict`` fit means evidence against the interface,
            # not a choice; mixed ``semantic``/``possible`` assessments are exactly what
            # a human has to decide, including ones already in the selection.
            for assessment in match.get("assessments") or []:
                identifier = assessment["candidateRef"]["interfaceId"]
                if identifier in roles or identifier in excluded:
                    continue
                if assessment.get("fit") not in {"semantic", "possible"}:
                    continue
                judgments = [row.get("judgment") for row in assessment.get("differences") or []]
                if judgments and all(judgment == "conflicts" for judgment in judgments):
                    # Every proved field conflicts: the Worker labelled the fit
                    # optimistically, but there is nothing for a human to weigh.
                    continue
                row = catalog_by_id.get(identifier)
                if row is None:
                    continue
                candidates.append(
                    _report_candidate(
                        identifier,
                        row,
                        items.get(identifier) or {},
                        assessment["fit"],
                        assessment_only=True,
                        selected=identifier in selected,
                    )
                )
            candidates.sort(
                key=lambda row: (
                    CANDIDATE_STATUS_RANK[row.status],
                    row.interface_id not in roles,
                    row.selected,
                    FIT_RANK.get(row.fit, 3),
                    row.interface_id,
                )
            )
            del candidates[REPORT_CANDIDATE_LIMIT:]
            reason_code, reason_detail = _report_reason(
                gaps,
                _report_hits(roles, excluded, selected, items, catalog_by_id),
                coverage,
                candidates,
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
