from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

from testing_agent.schemas.common import StrictRequest


class AddProjectMemberRequest(StrictRequest):
    name: str
    role: Literal["member", "viewer", "developer"]


class AddProjectMembersBatchRequest(StrictRequest):
    user_ids: list[str] = Field(min_length=1, max_length=50)
    role: Literal["member", "viewer", "developer"]
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    @field_validator("user_ids")
    @classmethod
    def unique_ids(cls, ids: list[str]) -> list[str]:
        if any(not value.strip() for value in ids):
            raise ValueError("用户 ID 不能为空")
        return list(dict.fromkeys(value.strip() for value in ids))


class ProjectMemberCandidateResponse(BaseModel):
    user_id: str
    name: str
    email: str | None = None
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ProjectMemberResponse(ProjectMemberCandidateResponse):
    role: Literal["owner", "member", "viewer", "developer"]


class ChangeProjectMemberRequest(StrictRequest):
    role: Literal["member", "viewer", "developer"]


class TransferProjectRequest(StrictRequest):
    user_id: str
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
