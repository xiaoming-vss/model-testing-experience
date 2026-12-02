"""Keep user-confirmed criteria when revising test points."""

from typing import TypedDict


class PointRevision(TypedDict):
    """User instruction and criteria already confirmed for the same point."""

    instruction: str
    previousCriteria: dict[str, dict[str, str]]


def build_point_revision(instruction: str, previous: dict) -> PointRevision:
    """Take the prior confirmation values from the points being revised."""
    return {
        "instruction": instruction,
        "previousCriteria": {
            point["id"]: point["confirmedCriteria"]
            for point in previous.get("testPoints", [])
            if "confirmedCriteria" in point
        },
    }


def retain_point_confirmations(value: dict, revision: PointRevision) -> None:
    """Keep quoted criteria and restore prior values when the model invents changes."""
    for point in value["testPoints"]:
        supplied = point.pop("confirmedCriteria", None)
        if supplied is None:
            continue
        prior = revision["previousCriteria"].get(point["id"], {})
        confirmed = {}
        for field, text in supplied.items():
            if text in revision["instruction"]:
                confirmed[field] = text
            elif field in prior:
                confirmed[field] = prior[field]
        if confirmed:
            point["confirmedCriteria"] = confirmed
