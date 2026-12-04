"""Validate frozen match inputs and resolve direct references for candidate retrieval."""

from __future__ import annotations

import json
import re
from graphlib import CycleError, TopologicalSorter
from typing import Any

from testing_agent_ai_worker.tasks.api_interface_match.contracts import INPUT_VERSION
from testing_agent_ai_worker.tasks.runtime_json import strict_json

CANDIDATE_LIMIT = 20
COMPLETE = {"complete", "empty"}
CATALOG_FIELDS = (
    "interfaceId",
    "recordVersion",
    "softwareRepositoryId",
    "softwareRepositoryName",
    "name",
    "method",
    "path",
    "fullPath",
    "generatable",
    "description",
    "tags",
    "requestSummary",
    "responseSummary",
    "summaryTruncated",
)


def parse_json(raw: str) -> Any:
    try:
        return strict_json(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("匹配结果必须是无重复字段的标准 JSON") from exc


def index(rows: list[dict], key: str) -> dict:
    result = {row[key]: row for row in rows}
    if len(result) != len(rows):
        raise ValueError("匹配数据中有重复标识")
    return result


def frozen_scope(frozen: dict, skill_name: str) -> tuple[dict, dict, list]:
    if (
        frozen.get("schemaVersion") != INPUT_VERSION
        or frozen.get("skillName") != skill_name
        or frozen.get("policyVersion") != "direct_reference/1.0"
    ):
        raise ValueError("不支持的接口匹配输入版本或技能")
    blocks = index(frozen["materialBlocks"], "sourceBlockId")
    catalog = index(frozen["catalog"], "interfaceId")
    repositories = frozen["repositories"]
    if (
        not blocks
        or not repositories
        or len(
            json.dumps(
                [frozen["materialBlocks"], frozen["materialItems"]], ensure_ascii=False
            ).encode()
        )
        > 1_000_000
        or sum(len(json.dumps(row, ensure_ascii=False).encode()) for row in catalog.values())
        > 1_500_000
    ):
        raise ValueError("匹配输入缺失或超出冻结范围限额")
    repo_by_id = index(
        [row for row in repositories if row.get("softwareRepositoryId")], "softwareRepositoryId"
    )
    for row in catalog.values():
        repo = repo_by_id.get(row["softwareRepositoryId"])
        if (
            not repo
            or repo["status"] not in {"complete", "limited"}
            or type(row["recordVersion"]) is not int
            or row["recordVersion"] < 1
        ):
            raise ValueError("接口目录项不属于可用的冻结仓库或版本无效")
    return blocks, catalog, repositories


def _quoted_id(identifier: str, quote: str) -> bool:
    return bool(re.search(rf"(?<![a-zA-Z0-9_.-]){re.escape(identifier)}(?![a-zA-Z0-9_.-])", quote))


def _reference(ref: dict, quote: str) -> tuple:
    repo = ref.get("softwareRepositoryId")
    if repo and not _quoted_id(repo, quote):
        raise ValueError("直接引用的仓库标识缺少材料依据")
    identifier, method, path = (ref.get(key) for key in ("interfaceId", "method", "path"))
    if ref["kind"] == "interface_id":
        if not identifier or method or path or not _quoted_id(identifier, quote):
            raise ValueError("接口 ID 引用必须与材料原文一致")
        return identifier, None, None, repo
    if (
        identifier
        or not method
        or not path
        or not re.search(
            rf"(?<![a-zA-Z0-9_])(?i:{re.escape(method)})\s+"
            rf"{re.escape(path)}(?![a-zA-Z0-9/._~-])",
            quote,
        )
    ):
        raise ValueError("方法和路径引用必须与材料原文一致")
    canonical = re.sub(r"/+", "/", "/" + path).rstrip("/") or "/"
    return None, method.upper(), canonical, repo


def _belongs(evidence_ids: list[str], evidence: dict, blocks: set[str]) -> bool:
    return all(key in evidence and evidence[key]["sourceBlockId"] in blocks for key in evidence_ids)


def analyze_scope(material: dict, blocks: dict) -> tuple[dict, dict, dict]:
    """Check evidence, action and dependency closure before sending candidate data."""
    evidence = index(material["evidence"], "evidenceId")
    for item in evidence.values():
        block = blocks.get(item["sourceBlockId"])
        if not block or len(item["quote"]) > 800 or item["quote"] not in block["text"]:
            raise ValueError("证据引用必须来自冻结材料的原文")
        item["locator"] = block["locator"]

    scenarios = index(material["scenarios"], "scenarioId")
    actions = index([action for row in scenarios.values() for action in row["actions"]], "actionId")
    if len(actions) > 150:
        raise ValueError("动作数超过 150")
    index([rule for action in actions.values() for rule in action["preconditions"]], "constraintId")
    graph: TopologicalSorter[str] = TopologicalSorter()
    references = {}
    for scenario in scenarios.values():
        local = set(scenario["sourceBlockIds"])
        if not local <= blocks.keys():
            raise ValueError("场景引用越出冻结材料")
        index(scenario["actions"], "order")
        for action in scenario["actions"]:
            sources = set(action["sourceBlockIds"])
            if (
                not sources <= local
                or any(
                    not set(rule["sourceBlockIds"]) <= sources for rule in action["preconditions"]
                )
                or not _belongs(
                    (action.get("stateTransition") or {}).get("evidenceIds", []), evidence, sources
                )
            ):
                raise ValueError("动作或约束证据越出场景材料")
            identities = []
            for ref in action["references"]:
                if not _belongs([ref["evidenceId"]], evidence, sources):
                    raise ValueError("直接引用缺少对应动作证据")
                identities.append(_reference(ref, evidence[ref["evidenceId"]]["quote"]))
            if len(set(identities)) != len(identities):
                raise ValueError("动作中直接引用重复")
            references[action["actionId"]] = identities
        for edge in scenario["dependencies"]:
            origin, target = edge["fromActionId"], edge["toActionId"]
            if (
                origin not in actions
                or target not in actions
                or not set(edge["sourceBlockIds"]) <= blocks.keys()
            ):
                raise ValueError("动作依赖越出冻结场景或材料")
            graph.add(target, origin)
        validate_gaps(
            scenario["unresolved"], evidence, scenarios, scenario_id=scenario["scenarioId"]
        )
    try:
        tuple(graph.static_order())
    except CycleError as exc:
        raise ValueError("动作依赖存在环") from exc
    validate_gaps(material["coverageGaps"], evidence, scenarios)
    return evidence, scenarios, references


def validate_gaps(
    gaps: list[dict],
    evidence: dict,
    scenarios: dict,
    *,
    scenario_id: str | None = None,
    action_id: str | None = None,
) -> None:
    for gap in gaps:
        scenario = scenarios.get(gap["scenarioId"])
        if (
            not scenario
            or (scenario_id is not None and scenario_id != gap["scenarioId"])
            or (action_id is not None and gap.get("actionId") not in {None, action_id})
        ):
            raise ValueError("缺口未关联当前冻结场景或动作")
        actions = {action["actionId"]: action for action in scenario["actions"]}
        selected = actions.values()
        effective_action = action_id if action_id is not None else gap.get("actionId")
        if effective_action is not None:
            if effective_action not in actions:
                raise ValueError("缺口引用未知动作")
            selected = [actions[effective_action]]
        constraints = {
            rule["constraintId"] for action in selected for rule in action["preconditions"]
        }
        owner = actions[action_id] if action_id is not None else scenario
        if not _belongs(gap["evidenceIds"], evidence, set(owner["sourceBlockIds"])) or (
            gap.get("constraintId") and gap["constraintId"] not in constraints
        ):
            raise ValueError("缺口引用未知约束或证据")


def _terms(value: str) -> set[str]:
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value).casefold()
    latin = re.findall(r"[a-z0-9]+", value)
    han = re.findall(r"[\u3400-\u9fff]+", value)
    return set(latin) | {word[i : i + 2] for word in han for i in range(max(1, len(word) - 1))}


class CandidateCatalog:
    """Deterministic retrieval over the whole authorized summary, before model comparison."""

    def __init__(self, catalog: dict, repositories: list[dict]) -> None:
        self.rows = catalog
        self.repository_ids = {row.get("softwareRepositoryId") for row in repositories}
        self.terms = {
            key: _terms(
                " ".join(
                    str(row.get(field, ""))
                    for field in (
                        "name",
                        "description",
                        "path",
                        "fullPath",
                        "tags",
                        "requestSummary",
                        "responseSummary",
                    )
                )
            )
            for key, row in catalog.items()
        }
        self.paths: dict[tuple[str, str], set[str]] = {}
        for key, row in catalog.items():
            for path in {row["path"], row["fullPath"]}:
                self.paths.setdefault((row["method"], path), set()).add(key)

    def retrieve(
        self, action: dict, references: list[tuple]
    ) -> tuple[list[dict], set[str], bool, bool]:
        matches = []
        for identifier, method, path, repo in references:
            found = (
                ({identifier} & self.rows.keys())
                if identifier
                else self.paths.get((method, path), set())
            )
            matches.append(
                {key for key in found if not repo or self.rows[key]["softwareRepositoryId"] == repo}
            )
        direct = matches[0] if matches and all(found == matches[0] for found in matches) else set()
        explicit = set().union(*matches)
        query = _terms(
            " ".join(
                [
                    action["verb"],
                    action["object"],
                    *(item["text"] for item in action["preconditions"]),
                ]
            )
        )
        pool = explicit if direct else self.rows.keys()
        ranked = sorted(
            pool,
            key=lambda key: (
                key not in explicit,
                -len(query & self.terms[key]),
                key,
            ),
        )
        rows = [
            {field: self.rows[key][field] for field in CATALOG_FIELDS if field in self.rows[key]}
            for key in ranked[:CANDIDATE_LIMIT]
        ]
        return rows, direct, len(ranked) > CANDIDATE_LIMIT, bool(references and not direct)

    def is_authorized_reference(self, ref: dict) -> bool:
        return (not ref.get("interfaceId") or ref["interfaceId"] in self.rows) and (
            not ref.get("softwareRepositoryId")
            or ref["softwareRepositoryId"] in self.repository_ids
        )
