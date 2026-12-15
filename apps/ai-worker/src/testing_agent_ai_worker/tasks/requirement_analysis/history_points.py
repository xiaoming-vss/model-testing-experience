"""Plan supplemental targets once across all impacts, then independently audit them."""

from typing import Any, Callable

from testing_agent_ai_worker.historical_requirement_artifacts import parse_historical_json
from testing_agent_ai_worker.historical_test_case_artifacts import point_key


def _checked_groups(
    value: object, impacts: set[str], confirmed: set[str], *, audit: bool
) -> list[dict[str, Any]]:
    result = parse_historical_json(value)
    if (
        not isinstance(result, dict)
        or set(result) != {"groups"}
        or not isinstance(result["groups"], list)
    ):
        raise ValueError("补测结果结构无效")
    missing = impacts.copy()
    titles: set[str] = set()
    for group in result["groups"]:
        if (
            not isinstance(group, dict)
            or set(group) != {"impactId", "points"}
            or not isinstance(group["impactId"], str)
            or group["impactId"] not in missing
            or not isinstance(group["points"], list)
        ):
            raise ValueError("补测规则重复或未知")
        missing.remove(group["impactId"])
        for point in group["points"]:
            if not isinstance(point, dict) or set(point) != {"title", "itemIds"}:
                raise ValueError("补测条目结构无效")
            refs = point["itemIds"]
            if (
                not isinstance(refs, list)
                or not refs
                or not all(isinstance(r, str) and r in confirmed for r in refs)
            ):
                raise ValueError("补测条目缺少有效确认依据")
            title = point["title"]
            if not isinstance(title, str) or not point_key(title) or len(title.splitlines()) != 1:
                raise ValueError("补测目标无效")
            if audit and point_key(title) in titles:
                raise ValueError("复核后补测点仍有重复")
            titles.add(point_key(title))
    if missing:
        raise ValueError("补测遗漏规则")
    return result["groups"]


def plan_points(
    source: dict[str, Any],
    batches: list[dict[str, Any]],
    invoke: Callable[[dict[str, Any]], object],
) -> None:
    """Attach reviewed points to one stable batch per impact for Studio and case planning."""
    confirmed = source["reviewContext"]["confirmedItems"]
    if not confirmed or not batches:
        return
    targets = {}
    impacts = {}
    coverage = []
    for batch, pair in zip(source["batches"], batches, strict=True):
        key = batch["impact"]["impactId"]
        impacts[key] = batch["impact"]
        targets.setdefault(key, pair["firstPass"])
        final = {
            f["caseId"]: f for output in pair.values() if output for f in output["caseFindings"]
        }
        for case_id, finding in final.items():
            if finding["decision"] in ("reuse", "modify"):
                coverage.append(
                    {
                        "title": source["fullCases"][case_id]["title"],
                        "impactIds": source["reviewContext"]["caseImpacts"][case_id],
                        "decision": finding["decision"],
                        "change": finding["modificationHint"],
                    }
                )
    data = {"impacts": list(impacts.values()), "coverage": coverage, "confirmedItems": confirmed}
    draft = _checked_groups(
        invoke({**data, "mode": "plan"}), set(impacts), set(confirmed), audit=False
    )
    groups = _checked_groups(
        invoke({**data, "mode": "audit", "draft": draft}), set(impacts), set(confirmed), audit=True
    )
    for group in groups:
        target = targets[group["impactId"]]
        target["supplementalPoints"] = [
            {"pointId": f"point-{n}", "title": p["title"]} for n, p in enumerate(group["points"], 1)
        ]
