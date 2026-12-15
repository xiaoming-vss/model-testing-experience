"""Independently challenge suggested retirements against confirmed requirement text."""

from collections.abc import Callable
from typing import Any

from testing_agent_ai_worker.historical_requirement_artifacts import parse_historical_json


def review_retirements(
    source: dict[str, Any],
    batches: list[dict[str, Any]],
    invoke: Callable[[dict[str, Any], str], object],
) -> None:
    """A reviewer can veto a recommendation, never promote another decision to retirement."""
    confirmed = source["reviewContext"]["confirmedItems"]
    proposed = {
        finding["caseId"]: finding
        for batch in batches
        for output in batch.values()
        if output
        for finding in output["caseFindings"]
        if finding["decision"] == "invalidate"
    }
    ids = list(proposed)
    for offset in range(0, len(ids), 6):
        group = ids[offset : offset + 6]
        payload = {
            "mode": "retirementReview",
            "confirmedItems": confirmed,
            "cases": [source["fullCases"][key] for key in group],
        }
        result = parse_historical_json(invoke(payload, f"retirement:{offset // 6 + 1}"))
        if (
            not isinstance(result, dict)
            or set(result) != {"reviews"}
            or not isinstance(result["reviews"], list)
        ):
            raise ValueError("失效复核结构无效")
        pending = set(group)
        for item in result["reviews"]:
            if not isinstance(item, dict) or set(item) != {
                "caseId",
                "decision",
                "reason",
                "itemIds",
            }:
                raise ValueError("失效复核条目无效")
            key, decision, refs, reason = (
                item["caseId"],
                item["decision"],
                item["itemIds"],
                item["reason"],
            )
            if not isinstance(key, str) or key not in pending:
                raise ValueError("失效复核用例重复或未知")
            pending.remove(key)
            if (
                decision not in ("invalidate", "needs_confirmation")
                or not isinstance(reason, str)
                or not reason.strip()
            ):
                raise ValueError("失效复核结论无效")
            if not isinstance(refs, list) or not all(
                isinstance(ref, str) and ref in confirmed for ref in refs
            ):
                raise ValueError("失效复核引用未知材料")
            if decision == "invalidate" and not refs:
                raise ValueError("失效复核缺少明确取消依据")
            finding = proposed[key]
            finding["decision"] = decision
            cited = f"（{'、'.join(refs)}）" if refs else ""
            finding["reason"] = f"全文复核{cited}：{reason}"
        if pending:
            raise ValueError("失效复核遗漏用例")
