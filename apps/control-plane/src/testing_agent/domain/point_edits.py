"""Reconcile a manual test-point edit against the actual candidate being edited."""

from typing import Any


def reconcile_point_edit(previous: dict[str, Any], edited: dict[str, Any]) -> None:
    before = {p["id"]: p for p in previous.get("testPoints", [])}
    after = {p["id"]: p for p in edited["testPoints"]}
    goals = edited.get("acceptanceCriteria", [])
    old_goals = {g["id"]: g for g in previous.get("acceptanceCriteria", [])}
    missing = old_goals.keys() - {g["id"] for g in goals}
    if missing:
        raise ValueError("不能删除验收条件，请转交或注明排除原因：" + "、".join(sorted(missing)))
    if before and not after and (not goals or any(not g.get("exclusionReason") for g in goals)):
        raise ValueError("清空测试点前须明确排除所有验收条件")

    removed = before.keys() - after.keys()
    changed = {key for key in before.keys() & after.keys() if before[key] != after[key]}
    stale = set()
    for key in changed:
        point = after[key]
        if "confirmedCriteria" in point and point["confirmedCriteria"] == before[key].get(
            "confirmedCriteria"
        ):
            del point["confirmedCriteria"]
            stale.add(key)
    for goal in goals:
        if goal.get("exclusionReason"):
            continue
        ids = set(goal["pointIds"])
        old = old_goals.get(goal["id"])
        reasons = []
        if old and ids != set(old["pointIds"]):
            reasons.append("关联测试点已变更，请复核覆盖语义")
        if affected := sorted(ids & changed):
            reasons.append("关联测试点 " + "、".join(affected) + " 已修改，请确认判据是否仍匹配")
        if ids & stale:
            reasons.append("原测试点确认内容已失效并清除")
        if reasons:
            goal.update(needsReview=True, reviewReason="；".join(reasons))

    # Review results are authored by the reviewer, not by the edit form.
    if "reviewIssues" in previous:
        edited["reviewIssues"] = [
            issue
            for issue in previous["reviewIssues"]
            if issue["targetType"] != "testPoint" or issue["targetId"] not in removed
        ]
    else:
        edited.pop("reviewIssues", None)
    if (
        before != after
        or previous.get("acceptanceCriteria", []) != goals
        or previous.get("coverageGaps", []) != edited.get("coverageGaps", [])
    ):
        edited["reviewStatus"] = "self_review_only"
    else:
        edited["reviewStatus"] = previous.get("reviewStatus", "self_review_only")
