from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

from testing_agent.schemas.common import StrictRequest


def parse_steps_json(value: Any) -> list[Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError("stepsJson 必须是合法的 JSON 数组") from exc
    if not isinstance(value, list):
        raise ValueError("stepsJson 必须是数组")
    return value


class UiCaseRequest(StrictRequest):
    name: str = Field(min_length=1, max_length=120)
    module: str = Field(default="", max_length=120)
    software_repository_id: str | None = Field(None, min_length=1, max_length=64)
    requirement_id: str | None = Field(None, min_length=1, max_length=64)
    steps_json: list[Any] = Field()
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    @field_validator("steps_json", mode="before")
    @classmethod
    def validate_steps_json(cls, value: Any) -> list[Any]:
        return parse_steps_json(value)


class UiCaseUpdateRequest(StrictRequest):
    name: str | None = Field(None, min_length=1, max_length=120)
    module: str | None = Field(None, max_length=120)
    software_repository_id: str | None = Field(None, min_length=1, max_length=64)
    requirement_id: str | None = Field(None, min_length=1, max_length=64)
    steps_json: list[Any] | None = Field(default=None)
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    @field_validator("steps_json", mode="before")
    @classmethod
    def validate_steps_json(cls, value: Any) -> list[Any] | None:
        return None if value is None else parse_steps_json(value)


class UiCaseImportResponse(BaseModel):
    imported: int
    imported_case_count: int
    imported_step_count: int
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class UiRequest(StrictRequest):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class UiLinkCreate(UiRequest):
    function_case_id: str = Field(min_length=1, max_length=64)
    coverage: Literal["full", "partial"]
    limitations: str = Field("", max_length=1000)


class UiLinkPatch(UiRequest):
    coverage: Literal["full", "partial"] | None = None
    limitations: str | None = Field(None, max_length=1000)


class UiView(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class CoverageView(UiView):
    link_id: str
    ui_case_id: str
    coverage: Literal["full", "partial"]
    source: Literal["generated", "manual"]
    limitations: str
    needs_review: bool
    review_reason: str


class FunctionCaseUiLinkView(CoverageView):
    ui_case_name: str
    ui_case_invalidated: bool


class FunctionCoverage(UiView):
    status: Literal["full", "partial", "none"] = "none"
    links: list[FunctionCaseUiLinkView] = Field(default_factory=list)


class UiCaseFunctionLinkView(CoverageView):
    function_case_id: str
    function_case_title: str
    function_case_module: str
    requirement_id: str
    requirement_name: str
    function_case_invalidated: bool
    reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class UiCaseSuiteRefView(UiView):
    item_id: str
    suite_id: str
    suite_name: str
    order_no: int
    enabled: bool


class UiCaseBase(UiView):
    case_id: str
    module: str
    software_repository_id: str | None
    software_repository_name: str
    step_count: int
    invalidated_at: datetime | None
    function_links: list[UiCaseFunctionLinkView]
    suite_ref_count: int


class UiCaseLibraryItem(UiCaseBase):
    project_id: str
    name: str
    requirement_id: str | None
    requirement_name: str
    created_at: datetime
    updated_at: datetime


class UiCaseDetailResponse(UiCaseLibraryItem):
    steps_json: list[Any]
    suite_refs: list[UiCaseSuiteRefView]


class UiCasePage(UiView):
    items: list[UiCaseLibraryItem]
    page: int
    page_size: int
    total: int


class ModuleCount(UiView):
    name: str
    count: int


class UiCaseSummary(UiView):
    total: int
    unbound_count: int
    needs_review_count: int
    invalidated_count: int
    modules: list[ModuleCount]


class UiSuiteItemView(UiCaseBase):
    item_id: str
    suite_id: str
    order_no: int
    enabled: bool
    case_name: str


class UiItemsRequest(UiRequest):
    case_ids: list[str] = Field(min_length=1)


class UiItemPatch(UiRequest):
    enabled: bool


class UiItemOrder(UiRequest):
    item_ids: list[str]


class UiItemsResponse(UiView):
    items: list[UiSuiteItemView]


class UiItemsAdded(UiItemsResponse):
    added_count: int
    skipped_count: int
