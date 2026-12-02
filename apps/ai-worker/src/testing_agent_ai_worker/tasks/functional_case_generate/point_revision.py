"""Check that revision criteria stay within what the user actually confirmed."""

from typing import TypedDict


class PointRevision(TypedDict):
    """User instruction and criteria already confirmed for the same point."""

    instruction: str
    previousCriteria: dict[str, dict[str, str]]


class UnconfirmedCriterionError(ValueError):
    """A confirmed criterion is neither prior confirmation nor quote of this round."""

    def __init__(self, point_index: int, field: str) -> None:
        self.path = f"$.testPoints[{point_index}].confirmedCriteria.{field}"
        super().__init__("确认判据须来自本轮用户原文或该测试点已有的确认。")


def validate_point_confirmations(value: dict, revision: PointRevision) -> None:
    """Require explicit user text for new or changed criteria in model output."""
    for index, point in enumerate(value["testPoints"]):
        prior = revision["previousCriteria"].get(point["id"], {})
        for field, text in point.get("confirmedCriteria", {}).items():
            if text != prior.get(field) and text not in revision["instruction"]:
                raise UnconfirmedCriterionError(index, field)
