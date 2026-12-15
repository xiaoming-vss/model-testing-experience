"""Produce editable historical case bodies only after final maintenance decisions."""

from collections.abc import Callable
from typing import Any

from testing_agent_ai_worker.historical_requirement_artifacts import parse_historical_json
from testing_agent_ai_worker.historical_test_case_artifacts import (
    effective_findings,
    validate_drafts,
)

DRAFT_BATCH_SIZE = 3
REVIEW_BATCH_SIZE = 6


def _read_batch(raw: object, originals: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    response = parse_historical_json(raw)
    if (
        not isinstance(response, dict)
        or set(response) != {"drafts"}
        or not isinstance(response["drafts"], list)
    ):
        raise ValueError("历史用例草稿响应结构无效")
    # Some models echo the snapshot numbering. Only strip a redundant, exact ordinal.
    for draft in response["drafts"]:
        if isinstance(draft, dict) and isinstance(draft.get("steps"), list):
            for n, step in enumerate(draft["steps"], 1):
                if (
                    isinstance(step, dict)
                    and type(step.get("position")) is int
                    and step["position"] == n
                ):
                    del step["position"]
    return validate_drafts(response["drafts"], originals)


def generate_drafts(
    source: dict[str, Any],
    batches: list[dict[str, Any]],
    invoke: Callable[[dict[str, Any], str], object],
) -> list[dict[str, Any]]:
    final = effective_findings(batches)
    ids = [key for key, item in final.items() if item["decision"] == "modify"]
    impacts = {b["impact"]["impactId"]: b["impact"] for b in source["batches"]}
    context = source["reviewContext"]
    drafts = []
    for offset in range(0, len(ids), DRAFT_BATCH_SIZE):
        keys = ids[offset : offset + DRAFT_BATCH_SIZE]
        originals = {k: source["fullCases"][k] for k in keys}
        links = {k: context["caseImpacts"][k] for k in keys}
        payload = {
            "mode": "draft",
            "confirmedItems": context["confirmedItems"],
            "impacts": {i: impacts[i] for values in links.values() for i in values},
            "cases": [
                {"case": originals[k], "finding": final[k], "impactIds": links[k]} for k in keys
            ],
        }
        session = f"draft:{offset // DRAFT_BATCH_SIZE + 1}"
        raw = invoke(payload, session)
        try:
            items = _read_batch(raw, originals)
        except ValueError:
            repair = {
                **payload,
                "instruction": "上次草稿未通过校验。请核对用例ID和条数，逐项提供修改后的非空操作与预期，禁止多余字段及原样返回。",
            }
            items = _read_batch(invoke(repair, session + ":retry"), originals)
        drafts.extend(items)
    return _review(source, drafts, invoke)


def _checked_review(
    raw: object, group: list[dict[str, Any]], originals: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    value = parse_historical_json(raw)
    if not isinstance(value, dict) or set(value) != {"accepted", "drafts"}:
        raise ValueError("草稿复核结构无效")
    accepted = value["accepted"]
    if (
        not isinstance(accepted, list)
        or not all(isinstance(k, str) and k in originals for k in accepted)
        or len(accepted) != len(set(accepted))
    ):
        raise ValueError("草稿复核通过列表无效")
    fixes = _read_batch(
        {"drafts": value["drafts"]}, {k: v for k, v in originals.items() if k not in accepted}
    )
    changed = {d["caseId"]: d for d in fixes}
    return [changed.get(d["caseId"], d) for d in group]


def _review(
    source: dict[str, Any],
    drafts: list[dict[str, Any]],
    invoke: Callable[[dict[str, Any], str], object],
) -> list[dict[str, Any]]:
    reviewed = []
    for offset in range(0, len(drafts), REVIEW_BATCH_SIZE):
        group = drafts[offset : offset + REVIEW_BATCH_SIZE]
        originals = {d["caseId"]: source["fullCases"][d["caseId"]] for d in group}
        payload = {
            "mode": "draftReview",
            "confirmedItems": source["reviewContext"]["confirmedItems"],
            "cases": [{"case": originals[d["caseId"]], "draft": d} for d in group],
        }
        session = f"draftReview:{offset // REVIEW_BATCH_SIZE + 1}"
        raw = invoke(payload, session)
        try:
            items = _checked_review(raw, group, originals)
        except ValueError:
            repair = {
                **payload,
                "instruction": "请重新核对结构，每项只能通过或修正一次，返回 accepted 和 drafts。",
            }
            items = _checked_review(invoke(repair, session + ":retry"), group, originals)
        reviewed.extend(items)
    return reviewed
