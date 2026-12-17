from typing import Annotated
from uuid import UUID

from pydantic import Field, StringConstraints

from testing_agent.schemas.agent import DTO, Input


class PreviewRequest(Input):
    request_id: UUID
    content: str = Field(min_length=1, max_length=1048576)


class CreateRequest(PreviewRequest):
    preview_token: str = Field(pattern=r"^[a-f0-9]{64}$")


class CreationPreview(DTO):
    project_id: str
    parent_id: str
    request_id: str
    name: str
    summary: str
    preview_token: str


class SprintCreated(DTO):
    project_id: str
    sprint_id: str
    request_id: str
    replayed: bool


class RequirementCreated(SprintCreated):
    requirement_id: str


class RequirementDraft(Input):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    document_content: str = Field(default="", max_length=1048576)
