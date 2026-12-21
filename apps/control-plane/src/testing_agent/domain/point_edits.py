"""Reconcile manual edits with the saved review and confirmations."""

from typing import Any


def reconcile_point_edit(previous: dict[str, Any], edited: dict[str, Any]) -> None:
    before = {p["id"]: p for p in previous["testPoints"]}
    points = edited["testPoints"]
    changed = points != previous["testPoints"]
    for point in points:
        old = before.get(point["id"])
        if old and old != point and old.get("confirmedCriteria") == point.get("confirmedCriteria"):
            point.pop("confirmedCriteria", None)

    targets = {
        "testPoint": {p["id"] for p in points},
        "assertion": {a["id"] for p in points for a in p["assertions"]},
        "missing": {None},
    }
    if "reviewIssues" in previous:
        edited["reviewIssues"] = [
            issue
            for issue in previous["reviewIssues"]
            if issue["targetId"] in targets[issue["targetType"]]
        ]
    else:
        edited.pop("reviewIssues", None)
    edited["reviewStatus"] = "self_review_only" if changed else previous["reviewStatus"]
