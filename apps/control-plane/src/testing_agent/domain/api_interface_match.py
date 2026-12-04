"""Match validation and deterministic confirmation rules."""

import json
import re
from graphlib import CycleError, TopologicalSorter
from typing import Any

from testing_agent.domain.api_interface import normalize_path
from testing_agent.domain.request_identity import request_signature
from testing_agent.schemas.api_interface_match import MatchOutput

MATCH_TYPE = "api_interface_match"
MATCH_STAGE = "match"
MATCH_CAPABILITY = "api_interface_match/1.0"
CONTEXT_VERSION = "api_match_context/1.0"
INPUT_VERSION = "api_interface_match_input/1.0"
POLICY_VERSION = "direct_reference/1.0"
COMPLETE = {"complete", "empty"}


def digest(value: Any) -> str:
    return request_signature("api-interface-match/1", {"value": value})


def _quoted_id(identifier: str, quote: str) -> bool:
    return bool(re.search(rf"(?<![a-zA-Z0-9_.-]){re.escape(identifier)}(?![a-zA-Z0-9_.-])", quote))


def direct_matches(
    action: dict[str, Any], evidence: dict[str, dict[str, Any]], catalog: list[dict[str, Any]]
) -> set[str] | None:
    """Every positive material reference must resolve to the same unique record."""
    matches: list[set[str]] = []
    for ref in action["references"]:
        item = evidence[ref["evidenceId"]]
        if item["sourceBlockId"] not in action["sourceBlockIds"]:
            return None
        quote = item["quote"]
        if ref.get("softwareRepositoryId") and not _quoted_id(ref["softwareRepositoryId"], quote):
            return None
        if ref["kind"] == "interface_id":
            identifier = ref.get("interfaceId")
            if not identifier or not _quoted_id(identifier, quote):
                return None
            found = {row["interfaceId"] for row in catalog if row["interfaceId"] == identifier}
        else:
            method, path = (ref.get("method") or "").upper(), ref.get("path")
            if (
                not method
                or not path
                or not re.search(
                    rf"(?<![a-zA-Z0-9_])(?i:{re.escape(method)})\s+"
                    rf"{re.escape(path)}(?![a-zA-Z0-9/._~-])",
                    quote,
                )
            ):
                return None
            try:
                canonical_path = normalize_path(path)
            except ValueError:
                return None
            found = {
                row["interfaceId"]
                for row in catalog
                if row["method"] == method and canonical_path in {row["path"], row["fullPath"]}
            }
        repo = ref.get("softwareRepositoryId")
        if repo:
            found &= {row["interfaceId"] for row in catalog if row["softwareRepositoryId"] == repo}
        matches.append(found)
    if not matches or any(found != matches[0] for found in matches):
        return None
    return matches[0]


def _unique(items: list[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    result = {item[key]: item for item in items}
    if len(result) != len(items):
        raise ValueError("duplicate ID")
    return result


def action_alignment(result: dict[str, Any], blocks: list[dict[str, Any]]) -> dict[str, str]:
    """Identify only uniquely aligned actions with the same evidence and dependency meanings."""
    by_block = {item["sourceBlockId"]: digest(item) for item in blocks}
    actions = {
        action["actionId"]: action
        for scenario in result["scenarios"]
        for action in scenario["actions"]
    }

    def source_hashes(item: dict[str, Any]) -> list[str]:
        return sorted(by_block[block] for block in item["sourceBlockIds"])

    identities = {
        action_id: digest(
            {
                "verb": action["verb"].strip().casefold(),
                "object": action["object"].strip().casefold(),
                "required": action["required"],
                "evidence": source_hashes(action),
                "constraints": [
                    [item["text"], item["basisStatus"], source_hashes(item)]
                    for item in action["preconditions"]
                ],
                "state": {
                    key: value
                    for key, value in action.get("stateTransition", {}).items()
                    if key != "evidenceIds"
                },
            }
        )
        for action_id, action in actions.items()
    }
    dependencies = [edge for item in result["scenarios"] for edge in item["dependencies"]]
    hashes = {
        action_id: digest(
            {
                "action": identity,
                "edges": sorted(
                    digest(
                        {
                            "from": identities[edge["fromActionId"]],
                            "to": identities[edge["toActionId"]],
                            "direction": edge["toActionId"] == action_id,
                            "kind": edge["kind"],
                            "binding": edge.get("binding"),
                            "evidence": source_hashes(edge),
                        }
                    )
                    for edge in dependencies
                    if action_id in (edge["fromActionId"], edge["toActionId"])
                ),
            }
        )
        for action_id, identity in identities.items()
    }
    counts: dict[str, int] = {}
    for value in hashes.values():
        counts[value] = counts.get(value, 0) + 1
    return {action: value for action, value in hashes.items() if counts[value] == 1}


def validate_match_output(raw: Any, frozen: dict[str, Any]) -> dict[str, Any]:
    """Validate all references before deriving any preselection or publishing a candidate."""
    if len(json.dumps(raw, ensure_ascii=False).encode()) > 1_500_000:
        raise ValueError("match output exceeds limit")
    result = MatchOutput.model_validate(raw).model_dump(
        mode="json", by_alias=True, exclude_none=True
    )
    blocks = _unique(frozen["materialBlocks"], "sourceBlockId")
    catalog = _unique(frozen["catalog"], "interfaceId")
    evidence = _unique(result["evidence"], "evidenceId")
    for item in evidence.values():
        block = blocks.get(item["sourceBlockId"])
        if not block or item["quote"] not in block["text"]:
            raise ValueError("invalid material quote")
        item["locator"] = block["locator"]
    scenarios = _unique(result["scenarios"], "scenarioId")
    all_actions = [action for row in scenarios.values() for action in row["actions"]]
    unsettled = {
        action["actionId"]
        for row in scenarios.values()
        for action in row["actions"]
        if any(gap.get("actionId") in {None, action["actionId"]} for gap in row["unresolved"])
    }
    actions = _unique(all_actions, "actionId")
    matches = _unique(result["actionMatches"], "actionId")
    if len(actions) > 150 or set(actions) != set(matches):
        raise ValueError("every action must have one match result")
    constraints = _unique(
        [constraint for action in all_actions for constraint in action["preconditions"]],
        "constraintId",
    )
    graph: TopologicalSorter[str] = TopologicalSorter()
    gaps = list(result["coverageGaps"])
    for scenario in scenarios.values():
        local = set(scenario["sourceBlockIds"])
        if not local <= blocks.keys():
            raise ValueError("unknown scenario source")
        orders = {action["order"] for action in scenario["actions"]}
        if len(orders) != len(scenario["actions"]):
            raise ValueError("duplicate action order")
        for action in scenario["actions"]:
            action_blocks = set(action["sourceBlockIds"])
            refs = action["references"]
            if (
                not action_blocks <= local
                or any(
                    not set(item["sourceBlockIds"]) <= action_blocks
                    for item in action["preconditions"]
                )
                or any(
                    item["evidenceId"] not in evidence
                    or evidence[item["evidenceId"]]["sourceBlockId"] not in action_blocks
                    for item in refs
                )
                or not set(action.get("stateTransition", {}).get("evidenceIds", []))
                <= evidence.keys()
            ):
                raise ValueError("unresolved action evidence")
            for ref in refs:
                is_id = ref["kind"] == "interface_id"
                if (
                    (is_id and (not ref.get("interfaceId") or ref.get("method") or ref.get("path")))
                    or (
                        not is_id
                        and (ref.get("interfaceId") or not ref.get("method") or not ref.get("path"))
                    )
                    or (
                        ref.get("softwareRepositoryId")
                        and ref["softwareRepositoryId"]
                        not in {repo.get("softwareRepositoryId") for repo in frozen["repositories"]}
                    )
                ):
                    raise ValueError("invalid direct reference")
        for edge in scenario["dependencies"]:
            origin, target = edge["fromActionId"], edge["toActionId"]
            if (
                origin not in actions
                or target not in actions
                or not set(edge["sourceBlockIds"]) <= blocks.keys()
            ):
                raise ValueError("unresolved dependency")
            graph.add(target, origin)
        gaps.extend(scenario["unresolved"])
    try:
        tuple(graph.static_order())
    except CycleError as exc:
        raise ValueError("cyclic dependencies") from exc
    complete = bool(frozen["repositories"]) and all(
        item["status"] in COMPLETE for item in frozen["repositories"]
    )
    for action_id, match in matches.items():
        assessed = {}
        gaps.extend(match["unresolved"])
        for assessment in match["assessments"]:
            ref = assessment["candidateRef"]
            identifier = ref["interfaceId"]
            if (
                identifier not in catalog
                or ref["recordVersion"] != catalog[identifier]["recordVersion"]
                or identifier in assessed
                or not set(assessment["evidenceIds"]) <= evidence.keys()
            ):
                raise ValueError("out-of-scope candidate or evidence")
            assessed[identifier] = assessment
        direct = direct_matches(actions[action_id], evidence, frozen["catalog"])
        ref = None
        if (
            complete
            and direct
            and len(direct) == 1
            and not match["unresolved"]
            and action_id not in unsettled
        ):
            identifier = next(iter(direct))
            assessment = assessed.get(identifier)
            if (
                assessment
                and assessment["fit"] == "direct"
                and all(
                    item["judgment"] in {"supports", "matches"}
                    for item in assessment["differences"]
                )
                and catalog[identifier]["generatable"]
            ):
                ref = assessment["candidateRef"]
        match["matchStatus"] = (
            "clear"
            if ref
            else "search_incomplete"
            if not complete
            else "needs_choice"
            if assessed
            else "unmatched"
        )
        if ref:
            match["preselectedRef"] = ref
    for gap in gaps:
        gap_scenario = scenarios.get(gap["scenarioId"])
        if (
            not gap_scenario
            or not set(gap["evidenceIds"]) <= evidence.keys()
            or (
                gap.get("actionId")
                and gap["actionId"] not in {a["actionId"] for a in gap_scenario["actions"]}
            )
            or (gap.get("constraintId") and gap["constraintId"] not in constraints)
        ):
            raise ValueError("unresolved coverage gap")
    return result
