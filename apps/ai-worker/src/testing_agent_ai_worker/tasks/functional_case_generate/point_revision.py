"""Keep user-confirmed assertions when revising test points."""

from typing import NotRequired, TypedDict


class PointRevision(TypedDict):
    """User instruction and assertions already confirmed for the same point."""

    instruction: str
    previous: dict
    attachment_note: NotRequired[str]


def revision_input(source: str, current: str, instruction: str, attachment_note: str) -> str:
    """Append the user revision only to the stage generation request."""
    return (
        f"{source}\n\n【当前阶段产物】\n{current}\n\n【本轮优化要求】\n"
        f"{instruction}{attachment_note}\n请输出优化后的完整阶段产物。"
    )


def retain_point_confirmations(value: dict, revision: PointRevision) -> None:
    """Keep quoted assertions and restore prior values when the model invents changes."""
    previous = {p["id"]: p for p in revision["previous"]["testPoints"]}
    for point in value["testPoints"]:
        supplied = point.pop("confirmedCriteria", None)
        prior = previous.get(point["id"], {}).get("confirmedCriteria", {})
        confirmed = prior.copy()
        for field, text in (supplied or {}).items():
            if text in revision["instruction"]:
                confirmed[field] = text
        if confirmed:
            point["confirmedCriteria"] = confirmed
