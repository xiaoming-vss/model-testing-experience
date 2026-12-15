"""Find and freeze project-owned historical cases by the adopted rule impacts."""

# transaction-bound: case reads and the candidate snapshot share the dispatch transaction.

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.domain.function_case_content import CaseContent
from testing_agent.domain.generation_chain import HISTORICAL_REQUIREMENT_STAGE
from testing_agent.domain.generation_source_closure import SourceClosureError
from testing_agent.domain.historical_requirement_artifacts import (
    validate_historical_input,
    validate_historical_output,
)
from testing_agent.domain.historical_test_case_artifacts import (
    VERIFICATION_BATCH_INPUT,
    VERIFICATION_RUN_INPUT,
    validate_verification_run_input,
    verification_run_header,
)
from testing_agent.models.function_test_case import FunctionTestCase
from testing_agent.repositories.function_test_case import FunctionTestCaseRepository
from testing_agent.services.generation_source_selection import ResolvedRunSources
from testing_agent.services.historical_requirement_inputs import historical_search_terms

CASES_PER_BATCH = 6
STEPS_PER_EXCERPT = 3
# Generic transitions often co-occur even across unrelated workflows.
_TRANSITIONS = {
    "等待",
    "完成",
    "成后",
    "进入",
    "处理",
    "成功",
    "失败",
    "生成",
    "显示",
    "进行",
    "阶段",
}


def freeze_historical_case(case: FunctionTestCase, requirement_id: str) -> dict[str, Any]:
    content = CaseContent.model_validate(case.content_json)
    full = {
        "caseId": case.case_id,
        "requirementId": requirement_id,
        "suiteId": case.suite_id,
        "module": case.module,
        "title": case.title,
        "contentScope": "full_case",
        "preconditions": [
            {"position": position, "text": text}
            for position, text in enumerate(content.preconditions, 1)
        ],
        "steps": [
            {"position": position, "action": step.action, "expected": step.expected}
            for position, step in enumerate(content.steps, 1)
        ],
    }
    encoded = json.dumps(full, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return {**full, "caseSnapshotId": sha256(encoded).hexdigest()}


def _impact_source(item: dict[str, Any]) -> dict[str, Any]:
    return {
        key: item[key]
        for key in (
            "impactId",
            "ruleEffect",
            "scope",
            "previousRule",
            "currentRule",
            "changeSummary",
        )
    }


@dataclass(frozen=True)
class _CaseTerms:
    case: dict[str, Any]
    title: set[str]
    preconditions: set[str]
    steps: list[set[str]]

    @classmethod
    def index(cls, case: dict[str, Any]) -> "_CaseTerms":
        return cls(
            case,
            _terms(f"{case['module']} {case['title']}"),
            _terms(" ".join(item["text"] for item in case["preconditions"])),
            [_terms(f"{step['action']} {step['expected']}") for step in case["steps"]],
        )


def _terms(text: str) -> set[str]:
    return historical_search_terms(text) | historical_search_terms(text, width=4)


def _excerpt(
    index: _CaseTerms, anchors: set[str], rules: set[str], context: set[str], common: set[str]
) -> tuple[tuple[int, int], dict[str, Any]] | None:
    """Prefer exact rule phrases. A weaker match needs corroboration in the same field."""

    def rank(field: set[str]) -> tuple[int, int]:
        hits = rules & field
        distinct = hits - common - _TRANSITIONS
        if anchors & field:
            tier = 2
        elif len(distinct) >= 2 and len(hits) >= 3:
            tier = 1
        else:
            tier = 0
        return tier, len(hits) + len(distinct) + len(context & field)

    case = index.case
    header = rank(index.title)
    precondition = rank(index.preconditions)
    steps = [(rank(field), step) for field, step in zip(index.steps, case["steps"], strict=True)]
    steps.sort(key=lambda pair: pair[0], reverse=True)
    best = steps[0][0] if steps else (0, 0)
    tier = max(header[0], precondition[0], best[0])
    if not tier:
        return None
    score = 3 * header[1] + precondition[1] + 2 * best[1]
    excerpt = [step for hit, step in steps[:STEPS_PER_EXCERPT] if hit[1]]
    excerpt.sort(key=lambda step: step["position"])
    return (tier, score), {**case, "contentScope": "matched_excerpt", "steps": excerpt}


async def build_historical_test_case_input(
    session: AsyncSession,
    *,
    project_id: str,
    requirement_id: str,
    sources: ResolvedRunSources,
) -> dict[str, Any]:
    """Use only adopted evidence and assign each case to its strongest match."""
    relation = next(
        (item for item in sources.selected_content if item.stage == HISTORICAL_REQUIREMENT_STAGE),
        None,
    )
    selected = next(
        (
            item
            for item in sources.manifest.selected_sources
            if item.stage == HISTORICAL_REQUIREMENT_STAGE
        ),
        None,
    )
    if relation is None or selected is None or selected.source_kind != "current":
        raise SourceClosureError("pending_upstream")
    try:
        material = validate_historical_input(relation.frozen_material)
        artifact = validate_historical_output(relation.content, material)
        confirmed = {
            item["itemId"]: item["text"]
            for item in material["currentRequirement"]["items"]
            if item["status"] == "confirmed"
        }
        if artifact["requirementId"] != requirement_id:
            raise ValueError("关联结果属于其他需求")
        identity = {
            "requirementId": requirement_id,
            "materialSnapshotId": artifact["materialSnapshotId"],
            "impactResultId": selected.snapshot_id,
        }
        impacts = [
            (link["historicalRequirementId"], _impact_source(item))
            for link in artifact["relations"]
            for item in link["impacts"]
            if item["reviewStatus"] == "proposed" and item["ruleEffect"] != "still_applies"
        ]
        return await _build_batches(
            session, project_id=project_id, identity=identity, impacts=impacts, confirmed=confirmed
        )
    except (ValueError, TypeError, KeyError) as exc:
        raise SourceClosureError("source_unknown") from exc


async def _build_batches(
    session: AsyncSession,
    *,
    project_id: str,
    identity: dict[str, Any],
    impacts: list[tuple[str, dict[str, Any]]],
    confirmed: dict[str, str],
) -> dict[str, Any]:
    candidates: dict[str, list[_CaseTerms]] = defaultdict(list)
    requirements_with_changes = {
        requirement_id
        for requirement_id, impact in impacts
        if impact["ruleEffect"] != "supplemented"
    }
    if requirements_with_changes:
        rows = await FunctionTestCaseRepository(session).list_active_for_historical_requirements(
            project_id, requirements_with_changes
        )
        for row, requirement_id in rows:
            candidates[requirement_id].append(
                _CaseTerms.index(freeze_historical_case(row, requirement_id))
            )

    common = {}
    for key, group in candidates.items():
        counts = Counter(term for c in group for term in c.title.union(c.preconditions, *c.steps))
        common[key] = {term for term, count in counts.items() if count * 2 > len(group)}

    batches: list[dict[str, Any]] = []
    full_cases: dict[str, dict[str, Any]] = {}
    matches: dict[str, list[tuple[tuple[int, int], str, dict[str, Any]]]] = defaultdict(list)
    for requirement_id, impact in impacts:
        scope = (value for values in impact["scope"].values() for value in values)
        context = historical_search_terms(" ".join([impact["changeSummary"], *scope]))
        rules: set[str] = set()
        anchors: set[str] = set()
        for rule in (impact["previousRule"], impact["currentRule"]):
            if not rule:
                continue
            tokens = _terms(rule)
            rules.update(tokens)
            phrases = {t for t in historical_search_terms(rule, width=4) if not t.isdigit()}
            anchors.update(re.findall(r"[\u3400-\u9fff]{2}(?=\s*\d)", rule))
            # Short commands and threshold rules may have no four-character Chinese phrase.
            anchors.update(phrases or {t for t in tokens - _TRANSITIONS if not t.isdigit()})
        anchors.difference_update(_TRANSITIONS)
        # A pure addition uses an empty batch to propose coverage for the new scenario.
        cases = [] if impact["ruleEffect"] == "supplemented" else candidates[requirement_id]
        for indexed in cases:
            hit = _excerpt(indexed, anchors, rules, context, common[requirement_id])
            if hit is not None:
                matches[indexed.case["caseId"]].append((hit[0], impact["impactId"], hit[1]))
                full_cases[indexed.case["caseId"]] = indexed.case

    owners: dict[str, list[tuple[tuple[int, int], dict[str, Any]]]] = defaultdict(list)
    case_impacts = {}
    for case_id, hits in matches.items():
        hits.sort(key=lambda hit: hit[0], reverse=True)
        score, owner, excerpt = hits[0]
        case_impacts[case_id] = [impact_id for _, impact_id, _ in hits]
        # Preserve the original step numbers for evidence across all matched rules.
        steps = {step["position"]: step for _, _, hit in hits for step in hit["steps"]}
        candidate = {**excerpt, "steps": [steps[i] for i in sorted(steps)]}
        # Keeping every original field proves completeness without another model call.
        full = full_cases[case_id]
        if {**candidate, "contentScope": "full_case"} == full:
            candidate = full
        owners[owner].append((score, candidate))
    for _, impact in impacts:
        matched = owners[impact["impactId"]]
        matched.sort(key=lambda item: item[0], reverse=True)
        for offset in range(0, max(len(matched), 1), CASES_PER_BATCH):
            batches.append(
                {
                    **verification_run_header(VERIFICATION_BATCH_INPUT, identity),
                    "batchId": f"batch-{len(batches) + 1}",
                    "impact": impact,
                    "candidateCases": [
                        case for _, case in matched[offset : offset + CASES_PER_BATCH]
                    ],
                }
            )
    return validate_verification_run_input(
        {
            **verification_run_header(VERIFICATION_RUN_INPUT, identity),
            "batches": batches,
            "fullCases": full_cases,
            "schemaVersion": "0.3",
            "reviewContext": {"confirmedItems": confirmed, "caseImpacts": case_impacts},
        }
    )
