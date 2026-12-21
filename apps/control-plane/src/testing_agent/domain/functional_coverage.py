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


def _covered_points(artifact: dict[str, Any]) -> set[str]:
    covered = {
        ref["pointId"]
        for case in artifact.get("cases", [])
        for ref in case.get("sourcePoints", [])
        if ref.get("stage") == "case_names"
    }
    for finding in artifact.get("historicalCaseFindings", []):
        covered.update(
            r["pointId"] for r in finding.get("pointRefs", []) if r.get("stage") == "case_names"
        )
    return covered


def _pending_points(artifact: dict[str, Any], points: dict[str, Any]) -> set[str]:
    rows = artifact.get("pendingTestPoints", [])
    if not isinstance(rows, list):
        raise ValueError("待确认测试点必须为数组")
    if not rows:
        return set()
    frozen = {p["id"]: p for p in points["testPoints"]}
    covered = _covered_points(artifact)
    if not covered:
        raise ValueError("待确认清单不能单独作为完整用例")
    pending: set[str] = set()
    for item in rows:
        pid = item["pointId"]
        if pid not in frozen or pid in pending or pid in covered:
            raise ValueError("待确认测试点未知、重复或已作为执行来源")
        point = frozen[pid]
        ids = [
            g["id"]
            for g in points.get("acceptanceCriteria", [])
            if "exclusionReason" not in g and g["pointIds"][:1] == [pid]
        ]
        if (
            item["name"] != point["name"]
            or item["criterionIds"] != ids
            or item["origin"] not in ("generation", "review")
            or not isinstance(item["reason"], str)
            or not item["reason"].strip()
            or point.get("confirmedCriteria", {}).get("expectedResult")
        ):
            raise ValueError("待确认测试点与原目标、判据或确认结论不一致")
        pending.add(pid)
    return pending


def validate_pending(
    artifact: dict[str, Any], material: dict[str, Any], points: dict[str, Any]
) -> None:
    disputes = _pending_points(artifact, points)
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
    if pending:
        covered = _covered_points(artifact) - protected
        for point in points.get("testPoints", []):
            refs = point.get("materialBlockIds")
            if point["id"] in covered and refs and set(refs) <= pending:
                raise ValueError("待确认测试点不能作为用例的执行来源")
    for goal in artifact.get("acceptanceEvidence", []):
        if (
            goal.get("status") in {"mapped", "historical"}
            and goal.get("materialBlockIds")
            and set(goal["materialBlockIds"]) <= pending
            and not (goal.get("pointIds") and set(goal["pointIds"]) <= protected)
        ):
            raise ValueError("仅有待确认依据的条件不能计入覆盖")
        if (
            goal.get("pointIds")
            and goal["pointIds"][0] in disputes
            and "exclusionReason" not in goal
        ):
            if goal["status"] != "pending" or goal["evidence"] or "historicalCaseId" in goal:
                raise ValueError("待确认测试点不可抵扣覆盖")
            continue
        if goal.get("status") == "pending" and (
            not goal["materialBlockIds"]
            or not set(goal["materialBlockIds"]) <= seen
            or protected.intersection(goal["pointIds"])
        ):
            raise ValueError("已确认条件不得转为待确认")


def validate_case_references(
    artifact: dict[str, Any], cases: list[dict[str, Any]], points: dict[str, Any]
) -> None:
    """These references are required to resolve even without a historical plan."""
    known_cases = {row.get("case_id") or row.get("caseId") for row in cases}
    known_cases.update(row["caseId"] for row in artifact.get("historicalCaseFindings", []))
    issues = artifact.get("reviewIssues", [])
    if not isinstance(issues, list):
        raise ValueError("审核意见必须为数组")
    for issue in issues:
        refs = issue.get("caseIds", [])
        if not isinstance(refs, list) or any(not key or key not in known_cases for key in refs):
            raise ValueError("审核意见引用了不存在的用例")
    if "testPoints" in points:
        known_points = {p["id"] for p in points["testPoints"]}
        for case in cases:
            for ref in case.get("sourcePoints", []):
                if ref["stage"] == "case_names" and ref["pointId"] not in known_points:
                    raise ValueError("用例引用了冻结版本中不存在的测试点")
