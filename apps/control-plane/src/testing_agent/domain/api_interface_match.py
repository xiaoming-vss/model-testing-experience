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
CAPTURE_CAPABILITY = "api_interface_capture/1.0"
CONTEXT_VERSION = "api_match_context/1.0"
INPUT_VERSION = "api_interface_match_input/1.0"
CAPTURE_MODE = "interface_capture"
CAPTURE_SKILL = "mtx-capture-api-interfaces"
POLICY_VERSION = "direct_reference/1.0"
COMPLETE = {"complete", "empty"}
COMPARISON_FIELDS = {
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
}


def _summary_field_exists(summary: dict[str, Any], pointer: str) -> bool:
    if not pointer.startswith("/") or re.search(r"~(?![01])", pointer):
        return False
    value: Any = {key: summary[key] for key in COMPARISON_FIELDS if key in summary}
    for token in pointer[1:].split("/"):
        key = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", key):
            if len(key) > len(str(len(value))) or int(key) >= len(value):
                return False
            value = value[int(key)]
        else:
            return False
    return True


def truncated_action_status(match: dict[str, Any]) -> str | None:
    if any(gap["code"] == "limit_reached" for gap in match["unresolved"]):
        return "needs_choice" if match["assessments"] else "search_incomplete"
    return None


def digest(value: Any) -> str:
    return request_signature("api-interface-match/1", {"value": value})


def _quoted_id(identifier: str, quote: str) -> bool:
    return bool(re.search(rf"(?<![a-zA-Z0-9_.-]){re.escape(identifier)}(?![a-zA-Z0-9_.-])", quote))


def _direct_reference_matches(
    ref: dict[str, Any],
    source_blocks: list[str],
    evidence: dict[str, dict[str, Any]],
    catalog: list[dict[str, Any]],
) -> set[str] | None:
    item = evidence[ref["evidenceId"]]
    if item["sourceBlockId"] not in source_blocks:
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
    return found


def direct_matches(
    action: dict[str, Any], evidence: dict[str, dict[str, Any]], catalog: list[dict[str, Any]]
) -> set[str] | None:
    """Every positive material reference must resolve to the same unique record."""
    matches = [
        _direct_reference_matches(ref, action["sourceBlockIds"], evidence, catalog)
        for ref in action["references"]
    ]
    if not matches or any(found != matches[0] for found in matches):
        return None
    return matches[0]


HTTP_ROUTE_MENTION = re.compile(
    r"(?<![a-z0-9_])(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)"
    r"`?(?:\s*:\s*|\s+)`?(?:https?://|/)",
    re.IGNORECASE,
)
ROUTE_MENTION = re.compile(
    r"https?://[^\s<>`\"']+"
    r"|(?<![\w./%~-])/+(?=[\w%{~.?-])"
    r"|(?<=[\u3400-\u9fff])/+(?=[a-z0-9_%{~.?-])"
    r"|(?<=[`\"'“‘])\s*/\s*(?=[`\"'”’])",
    re.IGNORECASE,
)
# Interface creation and import both use str(uuid4()).
UUID4_LITERAL = (
    r"(?:urn:uuid:)?(?:"
    r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
    r"|[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15})"
)
INTERFACE_ID_LABEL = (
    r"(?:接口\s*(?:id|uuid|标识符?|编号)"
    r"|(?<![a-z0-9_-])(?:interface|api)[\s_-]*(?:id|uuid)(?![a-z0-9_-]))"
)
STANDALONE_INTERFACE_ID = re.compile(UUID4_LITERAL, re.IGNORECASE)
LABELED_INTERFACE_ID = re.compile(
    rf"(?:{INTERFACE_ID_LABEL}|接口)"
    r"[\s`\"'”’]*(?:为|是|is\b)?\s*[:：=]?[\s`\"'“‘{\[(（]*"
    rf"{UUID4_LITERAL}(?![a-z0-9_-])"
    rf"|(?<![a-z0-9_-]){UUID4_LITERAL}(?![a-z0-9_-])"
    r"[\s`\"'”’}\])）]*(?:为|是|即|is\b)\s*(?:(?:平台|全局)\s*)?"
    rf"{INTERFACE_ID_LABEL}",
    re.IGNORECASE,
)
LITERAL_WRAPPERS = " \t\r\n\u3000`\"'“”‘’{}[]()（）【】<>《》.,，。:：;；!?！？"
IDENTIFIER_TOKEN = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")
INLINE_EMPHASIS = re.compile(
    r"(?P<marker>\*{1,3}|(?<![A-Za-z0-9_-])_{1,3})(?=\S)"
    r"(?P<text>[^\r\n]+?)(?<=\S)(?P=marker)"
)
INLINE_CODE = re.compile(r"(?P<marker>`+)(?P<text>[^\r\n]+?)(?P=marker)")


def _has_uuid_reference(quote: str) -> bool:
    # Match the displayed label while keeping the original quote for verification.
    text = INLINE_EMPHASIS.sub(r" \g<text> ", quote)
    text = INLINE_CODE.sub(r" \g<text> ", text)
    return bool(
        STANDALONE_INTERFACE_ID.fullmatch(text.strip(LITERAL_WRAPPERS))
        or LABELED_INTERFACE_ID.search(text)
    )


def literal_reference_evidence(
    evidence: dict[str, dict[str, Any]], catalog_ids: set[str]
) -> set[str]:
    """Identify quotes that need structured references before they can prove a match."""
    return {
        key
        for key, item in evidence.items()
        if HTTP_ROUTE_MENTION.search(item["quote"])
        or ROUTE_MENTION.search(item["quote"])
        or item["quote"].strip() == "/"
        or _has_uuid_reference(item["quote"])
        or not catalog_ids.isdisjoint(IDENTIFIER_TOKEN.findall(item["quote"]))
    }


def capture_direct_matches(
    action: dict[str, Any],
    evidence: dict[str, dict[str, Any]],
    catalog: list[dict[str, Any]],
    repositories: list[dict[str, Any]],
) -> set[str]:
    """Require an unambiguous reference in a scope that can establish uniqueness."""
    complete_repos = {
        row.get("softwareRepositoryId") for row in repositories if row["status"] in COMPLETE
    }
    complete = bool(repositories) and all(row["status"] in COMPLETE for row in repositories)
    matches = []
    anchors: set[str] = set()
    for ref in action["references"]:
        found = _direct_reference_matches(ref, action["sourceBlockIds"], evidence, catalog)
        if not found:
            return set()
        matches.append(found)
        repo = ref.get("softwareRepositoryId")
        if len(found) == 1 and (
            ref["kind"] == "interface_id" or (repo in complete_repos if repo else complete)
        ):
            anchors.update(found)
    return anchors.intersection(*matches)


def _unique(items: list[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    result = {item[key]: item for item in items}
    if len(result) != len(items):
        raise ValueError("duplicate ID")
    return result


def _validate_gaps(
    gaps: list[dict[str, Any]],
    evidence: dict[str, dict[str, Any]],
    scenarios: dict[str, dict[str, Any]],
    *,
    scenario_id: str | None = None,
    action_id: str | None = None,
) -> None:
    for gap in gaps:
        scenario = scenarios.get(gap["scenarioId"])
        declared_action = gap.get("actionId")
        if (
            not scenario
            or (scenario_id is not None and gap["scenarioId"] != scenario_id)
            or (action_id is not None and declared_action not in {None, action_id})
        ):
            raise ValueError("coverage gap is outside its scenario or action")

        effective_action = action_id or declared_action
        owners = [
            action
            for action in scenario["actions"]
            if effective_action is None or action["actionId"] == effective_action
        ]
        if not owners:
            raise ValueError("coverage gap references an unknown action in its scenario")
        source_blocks = set((owners[0] if action_id is not None else scenario)["sourceBlockIds"])
        constraint_id = gap.get("constraintId")
        if any(
            evidence.get(identifier, {}).get("sourceBlockId") not in source_blocks
            for identifier in gap["evidenceIds"]
        ) or (
            constraint_id is not None
            and not any(
                constraint["constraintId"] == constraint_id
                for action in owners
                for constraint in action["preconditions"]
            )
        ):
            raise ValueError("coverage gap references evidence or a constraint outside its scope")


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

    constraints = {
        item["constraintId"]: [
            item["text"],
            item["basisStatus"],
            source_hashes(item),
            *([item["verificationMode"]] if item.get("verificationMode") else []),
        ]
        for action in actions.values()
        for item in action["preconditions"]
    }
    identities = {
        action_id: digest(
            {
                "verb": action["verb"].strip().casefold(),
                "object": action["object"].strip().casefold(),
                "required": action["required"],
                "evidence": source_hashes(action),
                "constraints": [
                    constraints[item["constraintId"]] for item in action["preconditions"]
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
                            **(
                                {"constraint": constraints[edge["constraintId"]]}
                                if edge.get("constraintId") in constraints
                                else {}
                            ),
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


EXECUTION_GAPS = {"cross_request_data", "cross_request_state", "sequence_not_executed"}


def preselection(
    action: dict[str, Any],
    scenario: dict[str, Any],
    match: dict[str, Any],
    gaps: list[dict[str, Any]],
    evidence: dict[str, dict[str, Any]],
    catalog: list[dict[str, Any]],
    repositories: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Use one evidence policy both at publication and with the live catalog."""
    action_id = action["actionId"]
    if (
        not repositories
        or any(item["status"] not in COMPLETE for item in repositories)
        or any(item["basisStatus"] == "needs_confirmation" for item in action["preconditions"])
        or any(
            gap["scenarioId"] == scenario["scenarioId"]
            and gap.get("actionId") in {None, action_id}
            and gap["code"] not in EXECUTION_GAPS
            for gap in gaps
        )
        or any(gap["code"] not in EXECUTION_GAPS for gap in match["unresolved"])
        or any(
            gap.get("actionId") in {None, action_id} and gap["code"] not in EXECUTION_GAPS
            for gap in scenario["unresolved"]
        )
    ):
        return None
    direct = direct_matches(action, evidence, catalog)
    if not direct or len(direct) != 1:
        return None
    identifier = next(iter(direct))
    current = next(item for item in catalog if item["interfaceId"] == identifier)
    for item in match["assessments"]:
        ref = item["candidateRef"]
        if (
            ref == {"interfaceId": identifier, "recordVersion": current["recordVersion"]}
            and item["fit"] == "direct"
            and current["generatable"]
            and all(value["judgment"] in {"supports", "matches"} for value in item["differences"])
        ):
            return ref
    return None


def validate_match_output(raw: Any, frozen: dict[str, Any]) -> dict[str, Any]:
    """Validate all references before deriving any preselection or publishing a candidate."""
    if len(json.dumps(raw, ensure_ascii=False).encode()) > 1_500_000:
        raise ValueError("match output exceeds limit")
    result = MatchOutput.model_validate(raw).model_dump(
        mode="json", by_alias=True, exclude_none=True
    )
    capture = frozen.get("matchMode") == CAPTURE_MODE
    capture_result = result.get("matchMode") == CAPTURE_MODE
    if (capture_result and not capture) or (
        frozen.get("skillName") == CAPTURE_SKILL and not (capture and capture_result)
    ):
        raise ValueError("match result mode does not match the frozen task")
    if capture:
        # A worker finishing during rollout may still return the old graph shape.
        result["matchMode"] = CAPTURE_MODE
        result["coverageGaps"] = []
        for scenario in result["scenarios"]:
            scenario["dependencies"] = []
            scenario["unresolved"] = []
            for action in scenario["actions"]:
                action["preconditions"] = []
                action.pop("stateTransition", None)
        for match in result["actionMatches"]:
            if any(gap["code"] == "direct_reference_unresolved" for gap in match["unresolved"]):
                match["assessments"] = []
            match["unresolved"] = []
            for assessment in match["assessments"]:
                for difference in assessment["differences"]:
                    difference.pop("fieldPath", None)
    blocks = _unique(frozen["materialBlocks"], "sourceBlockId")
    catalog = _unique(frozen["catalog"], "interfaceId")
    evidence = _unique(result["evidence"], "evidenceId")
    for item in evidence.values():
        block = blocks.get(item["sourceBlockId"])
        if (
            not block
            or item["quote"] not in block["text"]
            or (capture and not item["quote"].strip())
        ):
            raise ValueError("invalid material quote")
        item["locator"] = block["locator"]
    scenarios = _unique(result["scenarios"], "scenarioId")
    all_actions = [action for row in scenarios.values() for action in row["actions"]]
    scenario_by_action = {
        action["actionId"]: row for row in scenarios.values() for action in row["actions"]
    }
    actions = _unique(all_actions, "actionId")
    matches = _unique(result["actionMatches"], "actionId")
    if len(actions) > 150 or set(actions) != set(matches):
        raise ValueError("every action must have one match result")
    _unique(
        [constraint for action in all_actions for constraint in action["preconditions"]],
        "constraintId",
    )
    graph: TopologicalSorter[str] = TopologicalSorter()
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
                        not capture
                        and ref.get("softwareRepositoryId")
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
            if edge.get("constraintId") and (
                edge["kind"] != "state"
                or edge["constraintId"]
                not in {rule["constraintId"] for rule in actions[target]["preconditions"]}
            ):
                raise ValueError("state dependency must reference a target action precondition")
            graph.add(target, origin)
        _validate_gaps(
            scenario["unresolved"], evidence, scenarios, scenario_id=scenario["scenarioId"]
        )
    _validate_gaps(result["coverageGaps"], evidence, scenarios)
    for action_id, match in matches.items():
        _validate_gaps(
            match["unresolved"],
            evidence,
            scenarios,
            scenario_id=scenario_by_action[action_id]["scenarioId"],
            action_id=action_id,
        )
    try:
        tuple(graph.static_order())
    except CycleError as exc:
        raise ValueError("cyclic dependencies") from exc
    complete = bool(frozen["repositories"]) and all(
        item["status"] in COMPLETE for item in frozen["repositories"]
    )
    for action_id, match in matches.items():
        assessed = {}
        for assessment in match["assessments"]:
            ref = assessment["candidateRef"]
            identifier = ref["interfaceId"]
            if (
                identifier not in catalog
                or ref["recordVersion"] != catalog[identifier]["recordVersion"]
                or identifier in assessed
                or not set(assessment["evidenceIds"]) <= evidence.keys()
                or (
                    capture_result
                    and (
                        not assessment["evidenceIds"]
                        or any(
                            evidence[key]["sourceBlockId"]
                            not in actions[action_id]["sourceBlockIds"]
                            for key in assessment["evidenceIds"]
                        )
                    )
                )
            ):
                raise ValueError("out-of-scope candidate or evidence")
            if any(
                "fieldPath" in difference
                and not _summary_field_exists(catalog[identifier], difference["fieldPath"])
                for difference in assessment["differences"]
            ):
                raise ValueError(
                    "interface evidence pointer is outside its frozen candidate summary"
                )
            assessed[identifier] = assessment
        ref = preselection(
            actions[action_id],
            scenario_by_action[action_id],
            match,
            result["coverageGaps"],
            evidence,
            frozen["catalog"],
            frozen["repositories"],
        )
        match["matchStatus"] = truncated_action_status(match) or (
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
    return result
