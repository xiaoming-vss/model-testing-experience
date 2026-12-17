"""Verify traceability of coverage repairs and shared checks against the frozen run."""

from typing import Any


def validate_coverage_links(
    artifact: dict[str, Any],
    verification: dict[str, Any],
    material: dict[str, Any],
    points: dict[str, Any],
) -> None:
    known_points = {p["id"] for p in points.get("testPoints", [])}
    blocks = {b["id"] for b in material.get("materialBlocks", [])}
    supplements = set()
    for batch in verification.get("batches", []):
        for phase in ("firstPass", "fullCasePass"):
            result = batch[phase]
            if result:
                for row in result.get(
                    "supplementalPoints", result.get("supplementalScenarios", [])
                ):
                    supplements.add(
                        (
                            result["batchId"],
                            result["impactId"],
                            phase,
                            row.get("pointId") or row["scenarioId"],
                        )
                    )
    findings = artifact["historicalCaseFindings"]
    active = {f["caseId"]: f["pointRefs"] for f in findings if f["decision"] in ("reuse", "modify")}
    for finding in findings:
        related = finding.get("retentionReview", {}).get("relatedCaseId")
        if related is not None and (
            related not in active or finding["decision"] != "needs_confirmation"
        ):
            raise ValueError("失效冲突未指向保留项")
    for group in artifact.get("sharedChecks", []):
        ids = group["caseIds"]
        if (
            not isinstance(ids, list)
            or len(set(ids)) != len(ids)
            or len(ids) < 2
            or not set(ids) <= active.keys()
        ):
            raise ValueError("共同检查包含无效引用")
    refs = dict(active)
    for case in artifact["cases"]:
        key = case.get("case_id")
        if key:
            if key in refs:
                raise ValueError("用例编号重复")
            refs[key] = case.get("sourcePoints", [])
    for links in refs.values():
        if not isinstance(links, list):
            raise ValueError("用例来源必须是列表")
        for link in links:
            key = link["pointId"]
            stage = link["stage"]
            if stage == "case_names":
                valid = key in known_points
            elif stage == "material":
                valid = key in blocks and bool(link.get("assertion"))
            else:
                valid = (
                    stage == "historical_test_case_verification"
                    and (link["batchId"], link["impactId"], link["round"], key) in supplements
                )
            if not valid:
                raise ValueError("覆盖引用不属于冻结来源")
    for check in artifact.get("coverageChecks", []):
        if check["blockId"] not in blocks or (
            check.get("pointId") is not None and check["pointId"] not in known_points
        ):
            raise ValueError("补充目标来自其他版本")
        if check["status"] == "needs_review" and "caseId" not in check:
            continue
        if check["status"] not in ("added", "matched") or not any(
            link["stage"] == "material"
            and link["pointId"] == check["blockId"]
            and link["assertion"] == check["target"]
            for link in refs[check["caseId"]]
        ):
            raise ValueError("补充结论没有对应的来源证据")


def validate_joint_checks(artifact: dict[str, Any]) -> None:
    eligible = {
        item["caseId"]: item
        for item in artifact.get("historicalCaseFindings", [])
        if item["decision"] in {"reuse", "modify"}
    }
    for group in artifact.get("jointChecks", []):
        members = group["members"]
        sources = group["sources"]
        if (
            not isinstance(sources, list)
            or not sources
            or not isinstance(members, list)
            or len(members) < 2
        ):
            raise ValueError("联合覆盖需要来源和多个独立分支")
        if any(
            not isinstance(group.get(k), str) or not group[k].strip()
            for k in ("target", "execution")
        ):
            raise ValueError("联合覆盖缺少目标或执行说明")
        seen = set()
        for member in members:
            key = member["caseId"]
            if key in seen or key not in eligible:
                raise ValueError("联合覆盖成员重复或不可用")
            seen.add(key)
            item = eligible[key]
            body = item.get("draft") or item["original"]
            steps = member["steps"]
            if (
                not isinstance(member["branch"], str)
                or not member["branch"].strip()
                or any(ref not in item["pointRefs"] for ref in sources)
                or not isinstance(steps, list)
                or not steps
                or any(type(i) is not int or not 1 <= i <= len(body["steps"]) for i in steps)
                or steps != sorted(set(steps))
            ):
                raise ValueError("分支来源或步骤不匹配")


def validate_pending(
    artifact: dict[str, Any], material: dict[str, Any], points: dict[str, Any]
) -> None:
    items: dict[str, list[str]] = {}
    confirmed = set()
    for function in material.get("functions", []):
        for section in function.get("sections", []):
            for item in section.get("items", []):
                if item.get("status") == "confirmed":
                    confirmed.update(item.get("materialBlockIds", []))
                elif item.get("status") == "unconfirmed":
                    for key in item.get("materialBlockIds", []):
                        items.setdefault(key, []).append(item["text"])
    pending = items.keys() - confirmed
    seen = set()
    for row in artifact.get("pendingConfirmations", []):
        key = row["blockId"]
        if key in seen or key not in pending or row["items"] != list(dict.fromkeys(items[key])):
            raise ValueError("待确认提示与材料不一致")
        seen.add(key)
    protected = {
        p["id"]
        for p in points.get("testPoints", [])
        if p.get("confirmedCriteria", {}).get("expectedResult")
    }
    for goal in artifact.get("acceptanceEvidence", []):
        if goal.get("status") == "pending" and (
            not goal["materialBlockIds"]
            or not set(goal["materialBlockIds"]) <= seen
            or protected.intersection(goal["pointIds"])
        ):
            raise ValueError("已确认条件不得转为待确认")
