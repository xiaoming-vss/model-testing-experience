from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

from testing_agent.schemas.common import StrictRequest

ApiCaseBodyType = Literal["none", "json", "form", "multipart", "raw"]


class ApiCaseFileRef(BaseModel):
    field: str = Field(min_length=1, max_length=120, pattern=r"^[^\r\n]+$")
    file_id: str = Field(default="", max_length=64)
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class ApiCaseFileMetadata(ApiCaseFileRef):
    test_data_version: int | None = Field(default=None, exclude_if=lambda value: value is None)
    filename: str = Field(default="", max_length=255)
    content_type: str = Field(default="", max_length=128)
    size: int = Field(default=0, ge=0)
    sha256: str = Field(default="", max_length=64)


class ApiCaseRequest(StrictRequest):
    name: str
    description: str = ""
    enabled: bool = True
    order_no: int = Field(default=0)
    method: str
    url_template: str = Field()
    headers_json: str = Field(default="")
    query_json: str = Field(default="")
    body_type: ApiCaseBodyType = Field(default="json")
    body_json: str = Field(default="")
    body_text: str = Field(default="")
    files: list[ApiCaseFileRef] = Field(default_factory=list)
    timeout_ms: int = Field(default=5000)
    continue_on_failure: bool = Field(default=False)
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    @field_validator("headers_json", "query_json", "body_json", mode="before")
    @classmethod
    def dump_json_like_value(cls, value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, str):
            return value
        return json.dumps(value, ensure_ascii=False)


class ApiCaseReorderRequest(BaseModel):
    case_ids: list[str] = Field(default_factory=list)
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class ApiCaseUpdateRequest(StrictRequest):
    name: str | None = None
    description: str | None = None
    enabled: bool | None = None
    order_no: int | None = Field(default=None)
    method: str | None = None
    url_template: str | None = Field(default=None)
    headers_json: str | None = Field(default=None)
    query_json: str | None = Field(default=None)
    body_type: ApiCaseBodyType | None = Field(default=None)
    body_json: str | None = Field(default=None)
    body_text: str | None = Field(default=None)
    files: list[ApiCaseFileRef] | None = Field(default=None)
    timeout_ms: int | None = Field(default=None)
    continue_on_failure: bool | None = Field(default=None)
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    @field_validator("headers_json", "query_json", "body_json", mode="before")
    @classmethod
    def dump_json_like_value(cls, value: Any) -> str | None:
        if value is None:
            return None
        if isinstance(value, str):
            return value
        return json.dumps(value, ensure_ascii=False)


class ApiCaseResponse(ApiCaseRequest):
    case_id: str = Field()
    collection_id: str = Field()
    # 请求只接受 {field, fileId}；响应返回服务端派生的完整元数据，泛型不变但契约按方向不同。
    files: list[ApiCaseFileMetadata] = Field(default_factory=list)  # type: ignore[assignment]
    created_at: datetime | str | None = Field(default="")
    updated_at: datetime | str | None = Field(default="")
    invalidated_at: datetime | None = Field(default=None)
    model_config = ConfigDict(from_attributes=True, populate_by_name=True, alias_generator=to_camel)
