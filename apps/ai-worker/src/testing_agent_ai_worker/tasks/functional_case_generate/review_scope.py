"""Select revision review targets from changes and unresolved findings."""

from typing import Any

REFERENCE_FIELDS = (
    "materialBlockIds",
    "testObjectIds",
    "impactAreaIds",
    "riskIds",
    "materialQuestionIds",
    "scopeQuestionIds",
)


def revision_scope(
    previous: dict[str, Any], candidate: dict[str, Any], issues: list[dict[str, Any]]
) -> dict[str, Any]:
    """Include direct changes, unresolved targets, and their immediate neighbours.

    Old references and modules matter when a correction moves or deletes a point.
    """
    before = {point["id"]: point for point in previous["testPoints"]}
    after = {point["id"]: point for point in candidate["testPoints"]}
    changed = [key for key, point in after.items() if point != before.get(key)]
    removed = [key for key in before if key not in after]
    changes = {
        "before": [before[key] for key in [*changed, *removed] if key in before],
        "after": [after[key] for key in changed],
    }
    targets = {issue["targetId"] for issue in issues if issue["targetType"] == "testPoint"}
    direct_ids = set(changed) | targets
    seeds = [*issues, *changes["before"], *changes["after"]]
    seeds.extend(point for key, point in before.items() if key in targets)
    seeds.extend(point for key, point in after.items() if key in targets)

    refs = {(field, value) for row in seeds for field in REFERENCE_FIELDS for value in row[field]}
    modules = {row["module"] for row in seeds if "module" in row}

    def affected(row: dict[str, Any]) -> bool:
        return row.get("module") in modules or any(
            (field, value) in refs for field in REFERENCE_FIELDS for value in row[field]
        )

    return {
        "changed": bool(changed or removed),
        "changes": {"testPoints": changes},
        "basis": [point for point in candidate["testPoints"] if point["id"] in direct_ids],
        "testPoints": [
            point
            for point in candidate["testPoints"]
            if point["id"] in direct_ids or affected(point)
        ],
    }
