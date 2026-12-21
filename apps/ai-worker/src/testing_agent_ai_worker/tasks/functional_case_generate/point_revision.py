"""Keep user-confirmed assertions when revising test points."""

from typing import TypedDict


class PointRevision(TypedDict):
    """User instruction and assertions already confirmed for the same point."""

    instruction: str
    previousPoints: dict[str, dict]


def build_point_revision(instruction: str, previous: dict) -> PointRevision:
    """Take the prior confirmation values from the points being revised."""
    return {
        "instruction": instruction,
        "previousPoints": {point["id"]: point for point in previous.get("testPoints", [])},
    }


def retain_point_confirmations(value: dict, revision: PointRevision) -> None:
    """Keep quoted assertions and restore prior values when the model invents changes."""
    for point in value["testPoints"]:
        supplied = point.pop("confirmedCriteria", None)
        prior = revision["previousPoints"].get(point["id"], {}).get("confirmedCriteria", {})
        confirmed = prior.copy()
        for field, text in (supplied or {}).items():
            if text in revision["instruction"]:
                confirmed[field] = text
        if confirmed:
            point["confirmedCriteria"] = confirmed
