"""Validate frozen match inputs and resolve direct references for candidate retrieval."""

from __future__ import annotations

import json
import re
from collections import deque
from graphlib import CycleError, TopologicalSorter
from itertools import chain, islice, zip_longest
from typing import Any

from testing_agent_ai_worker.tasks.api_interface_match.contracts import INPUT_VERSION
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError, strict_json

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
        raise ModelContractError("匹配结果必须是无重复字段的标准 JSON") from exc


def index(rows: list[dict], key: str) -> dict:
    result = {row[key]: row for row in rows}
    if len(result) != len(rows):
        raise ModelContractError("匹配数据中有重复标识")
    return result


def frozen_scope(frozen: dict, skill_name: str) -> tuple[dict, dict, list]:
    if (
        frozen.get("schemaVersion") != INPUT_VERSION
        or frozen.get("skillName") != skill_name
        or frozen.get("policyVersion") != "direct_reference/1.0"
    ):
        raise ModelContractError("不支持的接口匹配输入版本或技能")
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
        raise ModelContractError("匹配输入缺失或超出冻结范围限额")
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
            raise ModelContractError("接口目录项不属于可用的冻结仓库或版本无效")
    return blocks, catalog, repositories


def _quoted_id(identifier: str, quote: str) -> bool:
    return bool(re.search(rf"(?<![a-zA-Z0-9_.-]){re.escape(identifier)}(?![a-zA-Z0-9_.-])", quote))


def reference_identity(ref: dict, quote: str) -> tuple:
    repo = ref.get("softwareRepositoryId")
    if repo and not _quoted_id(repo, quote):
        raise ModelContractError("直接引用的仓库标识缺少材料依据")
    identifier, method, path = (ref.get(key) for key in ("interfaceId", "method", "path"))
    if ref["kind"] == "interface_id":
        if not identifier or method or path or not _quoted_id(identifier, quote):
            raise ModelContractError("接口 ID 引用必须与材料原文一致")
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
        raise ModelContractError("方法和路径引用必须与材料原文一致")
    canonical = re.sub(r"/+", "/", "/" + path).rstrip("/") or "/"
    return None, method.upper(), canonical, repo


def _belongs(evidence_ids: list[str], evidence: dict, blocks: set[str]) -> bool:
    return all(key in evidence and evidence[key]["sourceBlockId"] in blocks for key in evidence_ids)


def format_scope_issues(issues: list[str]) -> str:
    limit = 20
    detail = "；".join(issues[:limit])
    if len(issues) > limit:
        detail += f"；另有 {len(issues) - limit} 项同类错误"
    return detail


class GapReferenceError(ModelContractError):
    def __init__(self, issues: list[str]) -> None:
        super().__init__("缺口引用未知约束或证据：" + format_scope_issues(issues))


def analyze_scope(material: dict, blocks: dict) -> tuple[dict, dict, dict]:
    """Check evidence, action and dependency closure before sending candidate data."""
    evidence = index(material["evidence"], "evidenceId")
    issues = []
    for position, item in enumerate(evidence.values()):
        path = f"/evidence/{position}"
        block = blocks.get(item["sourceBlockId"])
        if block is None:
            issues.append(f"{path}/sourceBlockId 未在冻结材料中声明")
        elif item["quote"] not in block["text"]:
            issues.append(f"{path}/quote 必须逐字摘自所指冻结材料块")
        if len(item["quote"]) > 800:
            issues.append(f"{path}/quote 摘引不得超过 800 字")
        if block is not None:
            item["locator"] = block["locator"]

    scenarios = index(material["scenarios"], "scenarioId")
    actions = index([action for row in scenarios.values() for action in row["actions"]], "actionId")
    if len(actions) > 150:
        raise ModelContractError("动作数超过 150")
    index([rule for action in actions.values() for rule in action["preconditions"]], "constraintId")
    graph: TopologicalSorter[str] = TopologicalSorter()
    references = {}
    gap_issues = []
    for position, scenario in enumerate(scenarios.values()):
        path = f"/scenarios/{position}"
        local = set(scenario["sourceBlockIds"])
        if not local <= blocks.keys():
            issues.append(f"{path}/sourceBlockIds 必须引用冻结材料")
        orders = set()
        for offset, action in enumerate(scenario["actions"]):
            action_path = f"{path}/actions/{offset}"
            if action["order"] in orders:
                issues.append(f"{action_path}/order 在所属场景内重复")
            orders.add(action["order"])
            sources = set(action["sourceBlockIds"])
            if not sources <= local:
                issues.append(f"{action_path}/sourceBlockIds 必须属于场景的 sourceBlockIds")
            for rule_offset, rule in enumerate(action["preconditions"]):
                if not set(rule["sourceBlockIds"]) <= sources:
                    issues.append(
                        f"{action_path}/preconditions/{rule_offset}/sourceBlockIds"
                        " 必须属于动作的 sourceBlockIds"
                    )
            transition = action.get("stateTransition") or {}
            for evidence_offset, key in enumerate(transition.get("evidenceIds", [])):
                if not _belongs([key], evidence, sources):
                    issues.append(
                        f"{action_path}/stateTransition/evidenceIds/{evidence_offset}"
                        " 必须引用本次 evidence，来源须属于动作的 sourceBlockIds"
                    )
            identities = []
            for ref_offset, ref in enumerate(action["references"]):
                ref_path = f"{action_path}/references/{ref_offset}"
                if not _belongs([ref["evidenceId"]], evidence, sources):
                    issues.append(f"{ref_path}/evidenceId 直接引用缺少对应动作证据")
                    continue
                try:
                    identity = reference_identity(ref, evidence[ref["evidenceId"]]["quote"])
                except ValueError as exc:
                    issues.append(f"{ref_path} {exc}")
                    continue
                if identity in identities:
                    issues.append(f"{ref_path} 动作中直接引用重复")
                identities.append(identity)
            references[action["actionId"]] = identities
        for offset, edge in enumerate(scenario["dependencies"]):
            edge_path = f"{path}/dependencies/{offset}"
            origin, target = edge["fromActionId"], edge["toActionId"]
            if origin not in actions:
                issues.append(f"{edge_path}/fromActionId 必须引用本次输出的先行动作")
            if target not in actions:
                issues.append(f"{edge_path}/toActionId 必须引用本次输出的后续动作")
            if not set(edge["sourceBlockIds"]) <= blocks.keys():
                issues.append(f"{edge_path}/sourceBlockIds 必须引用冻结材料")
            if constraint := edge.get("constraintId"):
                if edge["kind"] != "state":
                    issues.append(f"{edge_path}/constraintId 只有 state 依赖可以填写此字段")
                elif target in actions and not any(
                    rule["constraintId"] == constraint for rule in actions[target]["preconditions"]
                ):
                    issues.append(f"{edge_path}/constraintId 必须引用 toActionId 的前置条件")
            if origin in actions and target in actions:
                graph.add(target, origin)
        gap_issues.extend(
            gap_reference_errors(
                scenario["unresolved"],
                evidence,
                scenarios,
                path=f"{path}/unresolved",
                scenario_id=scenario["scenarioId"],
            )
        )
    gap_issues.extend(
        gap_reference_errors(material["coverageGaps"], evidence, scenarios, path="/coverageGaps")
    )
    try:
        tuple(graph.static_order())
    except CycleError:
        issues.append("/scenarios 动作依赖存在环")
    if issues:
        issues.extend(gap_issues)
        raise ModelContractError(format_scope_issues(issues))
    if gap_issues:
        raise GapReferenceError(gap_issues)
    return evidence, scenarios, references


def gap_reference_errors(
    gaps: list[dict],
    evidence: dict,
    scenarios: dict,
    *,
    path: str,
    scenario_id: str | None = None,
    action_id: str | None = None,
) -> list[str]:
    issues = []
    for position, gap in enumerate(gaps):
        location = f"{path}/{position}"
        scenario = scenarios.get(gap["scenarioId"])
        if not scenario or (scenario_id is not None and scenario_id != gap["scenarioId"]):
            issues.append(f"{location}/scenarioId 必须指向缺口所属场景")
            continue
        if action_id is not None and gap.get("actionId") not in {None, action_id}:
            issues.append(f"{location}/actionId 必须指向缺口所在动作")
            continue
        actions = {action["actionId"]: action for action in scenario["actions"]}
        selected = list(actions.values())
        effective_action = action_id if action_id is not None else gap.get("actionId")
        if effective_action is not None:
            if effective_action not in actions:
                issues.append(f"{location}/actionId 必须指向该场景中声明的动作")
                continue
            selected = [actions[effective_action]]
        constraints = {
            rule["constraintId"] for action in selected for rule in action["preconditions"]
        }
        owner = actions[action_id] if action_id is not None else scenario
        source_blocks = set(owner["sourceBlockIds"])
        for offset, evidence_id in enumerate(gap["evidenceIds"]):
            item_path = f"{location}/evidenceIds/{offset}"
            if evidence_id not in evidence:
                owner_label = "当前动作输入" if action_id is not None else "本次结果"
                issues.append(f"{item_path} 未在{owner_label}的 evidence 声明")
            elif evidence[evidence_id]["sourceBlockId"] not in source_blocks:
                scope = "动作" if action_id is not None else "场景"
                issues.append(f"{item_path} 的证据来源超出所属{scope}的 sourceBlockIds")
        if gap.get("constraintId") and gap["constraintId"] not in constraints:
            scope = "所指动作" if effective_action is not None else "所属场景的动作"
            issues.append(f"{location}/constraintId 未在{scope}的 preconditions 声明")
    return issues


def search_terms(value: str) -> set[str]:
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value).casefold()
    latin = re.findall(r"[a-z0-9]+", value)
    han = re.findall(r"[\u3400-\u9fff]+", value)
    return set(latin) | {word[i : i + 2] for word in han for i in range(max(1, len(word) - 1))}


def _action_terms(action: dict) -> set[str]:
    return search_terms(
        " ".join(
            [action["verb"], action["object"], *(rule["text"] for rule in action["preconditions"])]
        )
    )


def _resource_terms(value: str) -> set[str]:
    return {term.removesuffix("s") if len(term) > 3 else term for term in search_terms(value)}


def _identifier_stem(name: str) -> str | None:
    return name[:-2].rstrip("_-") if name.lower().endswith("id") else None


class CandidateCatalog:
    """Deterministic retrieval over the whole authorized summary, before model comparison."""

    def __init__(self, catalog: dict, repositories: list[dict]) -> None:
        self.rows = catalog
        self.repository_ids = {row.get("softwareRepositoryId") for row in repositories}
        self.terms = {
            key: search_terms(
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
        self.providers: dict[str, tuple[set[str], list[dict]]] = {}
        for key, row in catalog.items():
            for path in {row["path"], row["fullPath"]}:
                self.paths.setdefault((row["method"], path), set()).add(key)
            leaf = row["path"].rstrip("/").rsplit("/", 1)[-1]
            if row["method"] in {"POST", "PUT"} and not leaf.startswith("{"):
                outputs = [
                    item
                    for item in row.get("responseSummary", {}).get("pointers", [])
                    if _identifier_stem(item["pointer"].rsplit("/", 1)[-1]) is not None
                ]
                if outputs:
                    self.providers[key] = (_resource_terms(leaf), outputs)

    def _summary(self, key: str) -> dict:
        return {field: self.rows[key][field] for field in CATALOG_FIELDS if field in self.rows[key]}

    def retrieve(
        self, action: dict, references: list[tuple], *, prefer_names: bool = False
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
        query = _action_terms(action)
        pool = explicit if direct else self.rows.keys()
        ranked = sorted(
            pool,
            key=lambda key: (
                key not in explicit,
                -len(query & search_terms(self.rows[key].get("name", ""))) if prefer_names else 0,
                -len(query & self.terms[key]),
                key,
            ),
        )
        rows = [self._summary(key) for key in ranked[:CANDIDATE_LIMIT]]
        return rows, direct, len(ranked) > CANDIDATE_LIMIT, bool(references and not direct)

    def dependency_hints(self, scenario: dict, references: dict) -> list[dict]:
        """Suggest a bounded set of possible providers, without establishing dependencies."""
        target_seed = []
        direct_seeds = []
        semantic_seeds = []
        actions = sorted(scenario["actions"], key=lambda item: item["order"], reverse=True)
        for position, action in enumerate(actions):
            candidates, direct, _, conflicting = self.retrieve(
                action, references[action["actionId"]], prefer_names=True
            )
            if conflicting:
                continue
            terms = _action_terms(action) | search_terms(scenario["title"])
            direct_seeds.append(
                [row["interfaceId"] for row in candidates if row["interfaceId"] in direct]
            )
            ranked_semantic = [
                row["interfaceId"]
                for row in candidates
                if row["interfaceId"] not in direct and terms & self.terms[row["interfaceId"]]
            ]
            if position == 0 and not direct:
                target_seed = ranked_semantic[:1]
            semantic_seeds.append(ranked_semantic)
        direct_keys, semantic_keys = (
            dict.fromkeys(key for rank in zip_longest(*group) for key in rank if key)
            for group in (direct_seeds, semantic_seeds)
        )
        # Keep the target visible even when the shared budget takes only a prefix.
        seeds = dict.fromkeys(chain(target_seed, direct_keys))
        hints = dict.fromkeys(islice(seeds, CANDIDATE_LIMIT))
        queue = deque(hints)
        fallback = deque(
            islice(
                (key for key in semantic_keys if key not in hints),
                CANDIDATE_LIMIT // 2 - len(target_seed),
            )
        )
        # Advance the provider search before admitting another lower-ranked semantic seed.
        while (queue or fallback) and len(hints) < CANDIDATE_LIMIT:
            if queue:
                providers = self._related_providers(queue.popleft())
                for key in islice(
                    (key for key in providers if key not in hints), CANDIDATE_LIMIT - len(hints)
                ):
                    hints[key] = None
                    queue.append(key)
            if fallback and len(hints) < CANDIDATE_LIMIT:
                key = fallback.popleft()
                if key not in hints:
                    hints[key] = None
                    queue.append(key)
        return [self._summary(key) for key in hints]

    def _related_providers(self, key: str) -> list[str]:
        consumer = self.rows[key]
        route = consumer["path"].strip("/").split("/")
        found = []
        for request in consumer.get("requestSummary", {}).get("pointers", []):
            location, _, name = request["pointer"].lstrip("/").partition("/")
            stem = _identifier_stem(name.rsplit("/", 1)[-1])
            if not stem and location == "path" and f"{{{name}}}" in route:
                position = route.index(f"{{{name}}}")
                stem = route[position - 1] if position else None
            if not stem or location not in {"path", "body", "query"}:
                continue
            resource = _resource_terms(stem)
            candidates = [
                provider
                for provider, (terms, outputs) in self.providers.items()
                if provider != key
                and resource & terms
                and any(
                    field["type"] == request["type"]
                    and (
                        (output := _identifier_stem(field["pointer"].rsplit("/", 1)[-1])) == ""
                        or (output and bool(resource & _resource_terms(output)))
                    )
                    for field in outputs
                )
            ]
            found.extend(
                sorted(
                    candidates,
                    key=lambda provider: self._provider_rank(
                        provider, route, consumer["softwareRepositoryId"]
                    ),
                )[:2]
            )
        return list(dict.fromkeys(found))

    def _provider_rank(
        self, key: str, route: list[str], repository: str
    ) -> tuple[bool, bool, int, str]:
        row = self.rows[key]
        provider_route = row["path"].strip("/").split("/")
        common_prefix = 0
        for expected, part in zip(route, provider_route):
            if expected != part:
                break
            common_prefix += 1
        return (
            row["softwareRepositoryId"] != repository,
            provider_route[-1] not in route,
            -common_prefix,
            key,
        )

    def is_authorized_reference(self, ref: dict) -> bool:
        return (not ref.get("interfaceId") or ref["interfaceId"] in self.rows) and (
            not ref.get("softwareRepositoryId")
            or ref["softwareRepositoryId"] in self.repository_ids
        )
