"""Contracts for transient CDP screencast & step overlay live preview."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _LiveContract(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class LiveBox(_LiveContract):
    x: float
    y: float
    width: float = Field(ge=0)
    height: float = Field(ge=0)


class LiveViewport(_LiveContract):
    width: int = Field(gt=0, le=8192)
    height: int = Field(gt=0, le=8192)


class UiRecordedLiveFrameInput(_LiveContract):
    mime: Literal["image/jpeg", "image/png"] = "image/jpeg"
    # ~550 KB raw binary max when base64-encoded.
    data: str = Field(min_length=1, max_length=750_000)
    width: int = Field(gt=0, le=4096)
    height: int = Field(gt=0, le=4096)
    device_width: int = Field(alias="deviceWidth", gt=0, le=8192)
    device_height: int = Field(alias="deviceHeight", gt=0, le=8192)
    current_url: str = Field(default="", alias="currentUrl", max_length=512)
    ts: float | None = None


class UiRecordedLivePhaseInput(_LiveContract):
    phase: Literal["launching", "exploring", "replaying", "repairing", "finishing"]
    case_index: int = Field(default=0, alias="caseIndex", ge=0)
    total_cases: int = Field(default=0, alias="totalCases", ge=0)
    function_case_id: str = Field(default="", alias="functionCaseId", max_length=128)
    function_case_title: str = Field(default="", alias="functionCaseTitle", max_length=256)
    repair_round: int = Field(default=0, alias="repairRound", ge=0)
    message: str = Field(default="", max_length=512)
    ts: float | None = None


class UiRecordedLiveStepInput(_LiveContract):
    phase: Literal["exploring", "replaying"]
    function_case_id: str = Field(default="", alias="functionCaseId", max_length=128)
    repair_round: int = Field(default=0, alias="repairRound", ge=0)
    step_order: int = Field(default=0, alias="stepOrder", ge=0)
    step_name: str = Field(default="", alias="stepName", max_length=256)
    keyword: str = Field(default="", max_length=64)
    locator_type: str | None = Field(default=None, alias="locatorType", max_length=32)
    locator_value: str | None = Field(default=None, alias="locatorValue", max_length=512)
    display_value: str | None = Field(default=None, alias="displayValue", max_length=256)
    status: Literal["running", "passed", "failed"]
    duration_ms: int | None = Field(default=None, alias="durationMs", ge=0)
    error_message: str | None = Field(default=None, alias="errorMessage", max_length=1000)
    box: LiveBox | None = None
    viewport: LiveViewport | None = None
    masked: bool = False
    ts: float | None = None


class UiRecordedLivePreviewRequest(_LiveContract):
    kind: Literal["frame", "phase", "step", "completed"]
    frame: UiRecordedLiveFrameInput | None = None
    phase: UiRecordedLivePhaseInput | None = None
    step: UiRecordedLiveStepInput | None = None
    status: str | None = Field(default=None, max_length=32)


class UiRecordedLivePreviewAck(_LiveContract):
    has_viewers: bool = Field(alias="hasViewers")
    suggested_interval_ms: int = Field(alias="suggestedIntervalMs")
