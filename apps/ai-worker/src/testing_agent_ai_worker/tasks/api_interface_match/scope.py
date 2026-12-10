"""Validate frozen match inputs and resolve direct references for candidate retrieval."""

from __future__ import annotations

import json
import re
from typing import Any

from testing_agent_ai_worker.tasks.api_interface_match.contracts import CAPTURE_MODE, INPUT_VERSION
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError, strict_json

CANDIDATE_LIMIT = 20
CATALOG_FIELDS = (
    "interfaceId",
    "recordVersion",
    "softwareRepositoryId",
    "softwareRepositoryName",
    "name",
    "method",
    "path",
    "fullPath",
    "description",
    "tags",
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


def frozen_scope(frozen: dict, skill_name: str) -> tuple[dict, dict]:
    if (
        frozen.get("schemaVersion") != INPUT_VERSION
        or frozen.get("skillName") != skill_name
        or frozen.get("policyVersion") != "direct_reference/1.0"
        or frozen.get("matchMode") not in (None, CAPTURE_MODE)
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
    return blocks, catalog


def _quoted_id(identifier: str, quote: str) -> bool:
    return bool(re.search(rf"(?<![a-zA-Z0-9_.-]){re.escape(identifier)}(?![a-zA-Z0-9_.-])", quote))


def _reference(ref: dict, quote: str) -> tuple:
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


def format_scope_issues(issues: list[str]) -> str:
    limit = 20
    detail = "；".join(issues[:limit])
    if len(issues) > limit:
        detail += f"；另有 {len(issues) - limit} 项同类错误"
    return detail


def _terms(value: str) -> set[str]:
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value).casefold()
    latin = re.findall(r"[a-z0-9]+", value)
    han = re.findall(r"[\u3400-\u9fff]+", value)
    return set(latin) | {word[i : i + 2] for word in han for i in range(max(1, len(word) - 1))}


def material_points(material: dict, blocks: dict) -> tuple[dict, dict]:
    evidence = index(material["evidence"], "evidenceId")
    points = index(material["points"], "actionId")
    issues = []
    for position, item in enumerate(evidence.values()):
        block = blocks.get(item["sourceBlockId"])
        if block is None or not item["quote"].strip() or item["quote"] not in block["text"]:
            issues.append(f"/evidence/{position}/quote 必须逐字摘自所指冻结材料块")
        else:
            item["locator"] = block["locator"]
    reference_keys = {}
    for position, point in enumerate(points.values()):
        path = f"/points/{position}"
        evidence_ids = set(point["evidenceIds"])
        if not evidence_ids <= evidence.keys():
            issues.append(f"{path}/evidenceIds 必须引用本次摘引")
        identities = []
        for offset, ref in enumerate(point["references"]):
            ref_path = f"{path}/references/{offset}"
            key = ref["evidenceId"]
            if key not in evidence_ids or key not in evidence:
                issues.append(f"{ref_path}/evidenceId 必须引用当前要点的摘引")
                continue
            try:
                identity = _reference(ref, evidence[key]["quote"])
            except ModelContractError as exc:
                issues.append(f"{ref_path} {exc}")
                continue
            if identity in identities:
                issues.append(f"{ref_path} 接口引用重复")
            identities.append(identity)
        reference_keys[point["actionId"]] = identities
    if issues:
        raise ModelContractError(format_scope_issues(issues))
    return evidence, reference_keys


class CandidateCatalog:
    def __init__(self, catalog: dict) -> None:
        self.rows = {key: self._summary(row) for key, row in catalog.items()}
        self.terms = {
            key: _terms(" ".join(str(value) for value in row.values()))
            for key, row in self.rows.items()
        }
        self.paths: dict[tuple[str, str], set[str]] = {}
        for key, row in self.rows.items():
            for path in {row["path"], row["fullPath"]}:
                self.paths.setdefault((row["method"], path), set()).add(key)

    @staticmethod
    def _summary(row: dict) -> dict:
        result = {key: row[key] for key in CATALOG_FIELDS if key in row}
        for key, fields in (
            ("requestSummary", ("fields", "query")),
            ("responseSummary", ("fields",)),
        ):
            summary = row.get(key, {})
            result[key] = {field: summary[field][:12] for field in fields if field in summary}
        return result

    def direct_match(self, references: list[tuple]) -> dict | None:
        matches = []
        for identifier, method, path, repo in references:
            found = (
                {identifier} & self.rows.keys()
                if identifier
                else self.paths.get((method, path), set())
            )
            matches.append(
                {key for key in found if not repo or self.rows[key]["softwareRepositoryId"] == repo}
            )
        if matches and len(matches[0]) == 1 and all(found == matches[0] for found in matches):
            return self.rows[next(iter(matches[0]))]
        return None

    def retrieve(self, point: dict) -> list[dict]:
        query = _terms(f"{point['verb']} {point['object']}")
        ranked = sorted(self.rows, key=lambda key: (-len(query & self.terms[key]), key))
        return [self.rows[key] for key in ranked[:CANDIDATE_LIMIT]]
