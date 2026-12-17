"""External findings never count as independent review or authenticated answers."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, StringConstraints

from testing_agent.schemas.agent import DTO, Input

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
IssueId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,48}$")]


class Question(Input):
    id: IssueId
    location: Text
    question: Text
    critical: StrictBool
    route: Literal["current", "material", "scope"]


class Report(Input):
    summary: Text
    suggestion: Text | None
    questions: list[Question] = Field(max_length=30)


class Answer(Input):
    id: IssueId
    answer: Text
    source: Literal["user_relay", "document", "code", "history", "inference"]
    evidence: Text


class Answers(Input):
    answers: list[Answer] = Field(min_length=1, max_length=30)


class Record(Input):
    content: str = Field(min_length=1, max_length=262144)


class CheckView(DTO):
    candidate_id: str
    snapshot_id: str
    round: int
    state: Literal[
        "unchecked",
        "ask_user",
        "investigate",
        "upstream",
        "ready",
        "user_decision",
        "limit",
        "revised",
    ]
    summary: str | None
    suggestion: str | None
    questions: list[Question]
    answers: list[Answer]
    parent_id: str | None
    child_id: str | None
