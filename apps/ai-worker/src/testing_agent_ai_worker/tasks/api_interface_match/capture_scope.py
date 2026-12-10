"""Validate frozen match inputs and resolve direct references for candidate retrieval."""

from __future__ import annotations

import re

from testing_agent_ai_worker.tasks.api_interface_match.scope import (
    CANDIDATE_LIMIT,
    COMPLETE,
    format_scope_issues,
    index,
    reference_identity,
    search_terms,
)
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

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

HTTP_ROUTE_MENTION = re.compile(
    r"(?<![a-z0-9_])(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)"
    r"`?(?:\s*:\s*|\s+)`?(?:https?://|/)",
    re.IGNORECASE,
)
BARE_ROUTE_QUOTE = re.compile(r"(?:https?://|/)\S*", re.IGNORECASE)
IDENTIFIER_TOKEN = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")


def literal_reference_evidence(evidence: dict, catalog_ids: set[str]) -> set[str]:
    """Identify quotes that need structured references before they can prove a match."""
    return {
        key
        for key, item in evidence.items()
        if HTTP_ROUTE_MENTION.search(item["quote"])
        or BARE_ROUTE_QUOTE.fullmatch(item["quote"].strip().strip("`\"'“”‘’"))
        or not catalog_ids.isdisjoint(IDENTIFIER_TOKEN.findall(item["quote"]))
    }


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
                identity = reference_identity(ref, evidence[key]["quote"])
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
    def __init__(self, catalog: dict, repositories: list[dict]) -> None:
        self.complete_repos = {
            row.get("softwareRepositoryId") for row in repositories if row["status"] in COMPLETE
        }
        self.complete = bool(repositories) and all(
            row["status"] in COMPLETE for row in repositories
        )
        self.rows = {key: self._summary(row) for key, row in catalog.items()}
        self.terms = {
            key: search_terms(" ".join(str(value) for value in row.values()))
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
        anchors: set[str] = set()
        for identifier, method, path, repo in references:
            scope = (
                {identifier} & self.rows.keys()
                if identifier
                else self.paths.get((method, path), set())
            )
            found = {
                key for key in scope if not repo or self.rows[key]["softwareRepositoryId"] == repo
            }
            matches.append(found)
            if len(found) == 1 and (
                identifier or (repo in self.complete_repos if repo else self.complete)
            ):
                anchors.update(found)
        if matches:
            eligible = anchors.intersection(*matches)
            if len(eligible) == 1:
                return self.rows[next(iter(eligible))]
        return None

    def retrieve(self, point: dict) -> list[dict]:
        query = search_terms(f"{point['verb']} {point['object']}")
        ranked = sorted(self.rows, key=lambda key: (-len(query & self.terms[key]), key))
        return [self.rows[key] for key in ranked[:CANDIDATE_LIMIT]]
