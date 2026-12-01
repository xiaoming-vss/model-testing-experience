"""DOM verification models for the first UI generation stage."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

LocatorType = Literal["css", "xpath", "label", "text", "role", "placeholder", "test_id", "testid"]


class Locator(BaseModel):
    model_config = ConfigDict(extra="forbid")

    locatorType: LocatorType
    locatorValue: str = Field(min_length=1, max_length=4096)


class LoginField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ref: str = Field(min_length=1, max_length=40)
    value: str = Field(min_length=1, max_length=240)


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["login", "click", "fill", "navigate", "wait", "stop"]
    ref: str = Field(default="", max_length=40)
    fields: list[LoginField] = Field(default_factory=list, max_length=6)
    value: str = Field(default="", max_length=250)


class SurfaceScope(BaseModel):
    """One source page or overlay container to confirm in the test environment."""

    model_config = ConfigDict(extra="forbid")

    scopeId: str = Field(min_length=1, max_length=240)
    pageId: str = Field(min_length=1, max_length=240)
    containerId: str = Field(default="", max_length=240)
    route: str = Field(default="", max_length=512)
    state: str = Field(min_length=1, max_length=240)
    stateMarker: str = Field(default="", max_length=160)
    navigation: list[str] = Field(default_factory=list, max_length=12)
    login: bool = False


class Verification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["confirmed", "ambiguous", "missing", "not_checked"]
    matches: int = Field(default=0, ge=0)
    tag: str = Field(default="", max_length=40)
    label: str = Field(default="", max_length=160)
    locator: Locator | None = None
    reason: str = Field(default="", max_length=500)


class RuntimeControl(BaseModel):
    model_config = ConfigDict(extra="forbid")

    runtimeControlId: str = Field(min_length=1, max_length=240)
    pageId: str = Field(min_length=1, max_length=240)
    containerId: str = Field(default="", max_length=240)
    scopeId: str = Field(min_length=1, max_length=240)
    tag: str = Field(min_length=1, max_length=40)
    role: str = Field(default="", max_length=80)
    label: str = Field(default="", max_length=160)
    locator: Locator
    matches: int = Field(default=0, ge=0)
