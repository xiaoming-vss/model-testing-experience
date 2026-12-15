"""Build a compact, immutable input for historical requirement analysis."""

# transaction-bound: retrieve evidence in the same transaction as the frozen stage input.

import json
import re
from collections import defaultdict
from itertools import islice
from typing import Any, NamedTuple

from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.domain.generation_source_closure import SourceClosureError
from testing_agent.domain.historical_requirement_artifacts import validate_historical_input
from testing_agent.domain.requirement_artifacts import validate_artifact
from testing_agent.repositories.historical_requirement_materials import (
    iter_project_materials,
    read_adopted_relation_results,
)
from testing_agent.services.generation_source_selection import ResolvedRunSources

MATCHES_PER_FUNCTION = 5
CONTEXT_SECTIONS = ("页面入口", "功能目标与背景")
CONTEXT_PER_SECTION = 3


class _Match(NamedTuple):
    score: int
    requirement_id: str
    snapshot_id: str
    evidence: list[dict[str, Any]]


RULE_RELATIONS = {
    "still_applies": "depends_on",
    "supplemented": "supplements",
    "changed": "changes",
    "replaced": "replaces",
    "retired": "changes",
}


def _items(functions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    for f_index, function in enumerate(functions, 1):
        sections = function["sections"]
        for s_index, section in enumerate(sections, 1):
            for i_index, item in enumerate(section["items"], 1):
                result.append(
                    {
                        "itemId": f"{f_index}-{s_index}-{i_index}",
                        "functionId": function["id"],
                        "functionName": function["name"],
                        "sectionTitle": section["title"],
                        "text": item["text"],
                        "status": item["status"],
                        "materialBlockIds": item["materialBlockIds"],
                    }
                )
    return result


def historical_search_terms(text: str, *, width: int = 2) -> set[str]:
    """Build comparable words and Chinese n-grams for historical retrieval."""
    terms: set[str] = set()
    for word in re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", text.casefold()):
        if "\u3400" <= word[0] <= "\u9fff":
            terms.update(word[i : i + width] for i in range(len(word) - width + 1))
        else:
            terms.add(word)
    return terms


def _confirmed_edges(contents: list[str]) -> list[dict[str, Any]]:
    edges: list[dict[str, Any]] = []
    for content in contents:
        result = json.loads(content)
        for relation in result["relations"]:
            for impact in relation["impacts"]:
                if impact["reviewStatus"] == "proposed":
                    edges.append(
                        {
                            "fromRequirementId": result["requirementId"],
                            "fromMaterialSnapshotId": result["materialSnapshotId"],
                            "toRequirementId": relation["historicalRequirementId"],
                            "toMaterialSnapshotId": relation["historicalMaterialSnapshotId"],
                            "relationType": RULE_RELATIONS[impact["ruleEffect"]],
                            "scope": impact["scope"],
                        }
                    )
    return edges


async def build_historical_requirement_input(
    session: AsyncSession,
    *,
    project_id: str,
    requirement_id: str,
    sources: ResolvedRunSources,
) -> dict[str, Any]:
    """Shortlist material evidence; only this compact projection is sent to the model."""
    material = next(
        (item for item in sources.selected_content if item.stage == "extracting_text"), None
    )
    selected = next(
        (item for item in sources.manifest.selected_sources if item.stage == "extracting_text"),
        None,
    )
    if material is None or selected is None or selected.source_kind != "current":
        raise SourceClosureError("pending_upstream")
    try:
        current = {
            "requirementId": requirement_id,
            "materialSnapshotId": selected.snapshot_id,
            "items": _items(
                validate_artifact(material.content, "document_extraction")["functions"]
            ),
        }
        history = await _shortlist(session, project_id=project_id, current=current)
        versions = {
            item["requirementId"]: item["materialSnapshotId"] for item in [current, *history]
        }
        known = []
        if history:
            results = await read_adopted_relation_results(
                session, project_id=project_id, requirement_ids=set(versions)
            )
            for edge in _confirmed_edges(results):
                if (
                    all(
                        versions.get(edge[f"{side}RequirementId"])
                        == edge[f"{side}MaterialSnapshotId"]
                        for side in ("from", "to")
                    )
                    and edge not in known
                ):
                    known.append(edge)
        return validate_historical_input(
            {
                "schemaVersion": "0.1",
                "artifactType": "historical_requirement_relation_input",
                "currentRequirement": current,
                "historicalRequirements": history,
                "knownRelations": known,
            }
        )
    except (ValueError, TypeError, KeyError) as exc:
        raise SourceClosureError("source_unknown") from exc


async def _shortlist(
    session: AsyncSession, *, project_id: str, current: dict[str, Any]
) -> list[dict[str, Any]]:
    requirement_id = current["requirementId"]
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in current["items"]:
        groups[item["functionId"]].append(item)
    queries = [
        (items[0]["functionName"], " ".join(item["text"] for item in items))
        for items in groups.values()
    ]
    terms = [historical_search_terms(f"{name} {body}") for name, body in queries]
    prior = await read_adopted_relation_results(
        session, project_id=project_id, requirement_ids={requirement_id}
    )
    preferred = {edge["toRequirementId"] for edge in _confirmed_edges(prior)}
    matches: list[list[_Match]] = [[] for _ in queries]
    async for row in iter_project_materials(
        session, project_id=project_id, current_requirement_id=requirement_id
    ):
        if not row.functions:
            continue
        historical = json.loads(row.functions) if isinstance(row.functions, str) else row.functions
        if not isinstance(historical, list):
            continue
        try:
            historical_items = _items(historical)
        except (KeyError, TypeError, ValueError):
            # Adopted legacy material that is not readable-material 0.2 cannot supply
            # evidence; skip it instead of blocking the whole stage.
            continue
        by_function: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in historical_items:
            by_function[item["functionId"]].append(item)
        for items in by_function.values():
            function_name = items[0]["functionName"]
            fields = [historical_search_terms(item["text"]) for item in items]
            title = historical_search_terms(function_name)
            for index, (name, body) in enumerate(queries):
                explicit = row.requirement_id in body
                known = row.requirement_id in preferred
                same = function_name == name
                query = terms[index]
                bucket = matches[index]
                for score, bundle in _rank_function(
                    items,
                    fields,
                    len(query & title),
                    query,
                    explicit=explicit,
                    known=known,
                    same=same,
                ):
                    bucket.append(_Match(score, row.requirement_id, row.snapshot_id, bundle))
                bucket.sort(key=lambda match: match.score, reverse=True)
                del bucket[MATCHES_PER_FUNCTION:]

    history: dict[str, dict[str, Any]] = {}
    for bucket in matches:
        for _, requirement_id, snapshot_id, evidence_items in bucket:
            entry = history.setdefault(
                requirement_id,
                {"requirementId": requirement_id, "materialSnapshotId": snapshot_id, "items": []},
            )
            for evidence in evidence_items:
                if evidence not in entry["items"]:
                    entry["items"].append(evidence)
    return list(history.values())


def _rank_function(
    items: list[dict[str, Any]],
    fields: list[set[str]],
    title_overlap: int,
    query: set[str],
    *,
    explicit: bool,
    known: bool,
    same: bool,
) -> list[tuple[int, list[dict[str, Any]]]]:
    """Give the strongest rule the function's context score without consuming rule slots."""
    ranked = sorted(
        ((len(query & field), item) for field, item in zip(fields, items, strict=True)),
        key=lambda pair: pair[0],
        reverse=True,
    )
    best = ranked[0][0]
    if not (explicit or same):
        minimum = 1 if known else 2
        if title_overlap + best < minimum:
            return []
    extra: list[dict[str, Any]] = []
    for section in CONTEXT_SECTIONS:
        candidates = (item for _, item in ranked if item["sectionTitle"] == section)
        extra.extend(islice(candidates, CONTEXT_PER_SECTION))
    rules = [
        (score, item) for score, item in ranked if item["sectionTitle"] not in CONTEXT_SECTIONS
    ]
    bonus = 1000 * explicit + 100 * known + 8 * same + title_overlap
    if not rules:
        return [(best + bonus, extra)]
    result = []
    for position, (score, item) in enumerate(rules[:MATCHES_PER_FUNCTION]):
        weight = (score if position else best) + bonus
        if weight:
            result.append((weight, [item, *extra]))
    return result
