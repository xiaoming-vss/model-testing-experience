"""Requirement-level status shared by the panorama and interface configuration."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, cast

from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.config import get_settings
from testing_agent.domain.api_interface_match import MATCH_STAGE, MATCH_TYPE
from testing_agent.repositories.api_interface_config import (
    active_match_attempt,
    configuration_attempt_status,
    legacy_interface_source_count,
)
from testing_agent.repositories.generation_candidate_storage import candidate_stage_scope
from testing_agent.repositories.generation_schema import candidate_schema_installed
from testing_agent.schemas.api_interface_config import ConfigAttempt
from testing_agent.schemas.requirement_design import DesignKind

LegacySourceState = Literal["none", "unique", "ambiguous"]
AutoCaptureBlockedReason = Literal["disabled", "stage_active", "ambiguous_legacy_source"]
CATALOG_FAILURE_CODE = "repo_query_failed"
CATALOG_FAILURE_MESSAGE = "接口目录查询失败，请重试"


def attempt_view(attempt_id: str, status: str, context: dict[str, Any] | None) -> ConfigAttempt:
    result = context or {}
    candidate_id = result.get("candidateId")
    if status in {"pending", "claimed"}:
        public_status: Literal["queued", "running", "succeeded", "empty", "failed"] = "queued"
    elif status == "running":
        public_status = "running"
    elif status == "success":
        public_status = "succeeded" if candidate_id else "empty"
    else:
        public_status = "failed"

    error_code = error_message = ""
    if public_status == "failed":
        if result.get("errorCode") == CATALOG_FAILURE_CODE:
            error_code, error_message = CATALOG_FAILURE_CODE, CATALOG_FAILURE_MESSAGE
        else:
            error_code, error_message = "match_failed", "匹配未完成，请重试"
    return ConfigAttempt(
        attempt_id=attempt_id,
        status=public_status,
        candidate_id=candidate_id,
        error_code=error_code,
        error_message=error_message,
        warnings=result.get("warnings", []),
    )


@dataclass(frozen=True)
class InterfaceConfigurationState:
    unified_enabled: bool
    match_enabled: bool
    latest_capture: tuple[ConfigAttempt, datetime] | None
    active_match_id: str | None
    legacy_source_count: int

    @property
    def legacy_source_state(self) -> LegacySourceState:
        if self.legacy_source_count > 1:
            return "ambiguous"
        return "unique" if self.legacy_source_count else "none"

    def auto_capture_blocked(
        self, *, has_current: bool, can_execute: bool = True
    ) -> AutoCaptureBlockedReason | None:
        if not (self.unified_enabled and self.match_enabled and can_execute):
            return "disabled"
        if self.active_match_id:
            return "stage_active"
        if not has_current and self.legacy_source_state == "ambiguous":
            return "ambiguous_legacy_source"
        return None


async def interface_configuration_state(
    session: AsyncSession, requirement_id: str
) -> InterfaceConfigurationState:
    if not await candidate_schema_installed(session):
        return InterfaceConfigurationState(False, False, None, None, 0)
    settings = get_settings().api_interface_match
    matching = await candidate_stage_scope(
        session, requirement_id=requirement_id, kind=cast(DesignKind, MATCH_TYPE), stage=MATCH_STAGE
    )
    capture = await configuration_attempt_status(session, requirement_id, None)
    return InterfaceConfigurationState(
        unified_enabled=settings.unified_config_enabled,
        match_enabled=settings.enabled,
        latest_capture=(attempt_view(capture[0], capture[1], capture[2]), capture[3])
        if capture
        else None,
        active_match_id=(
            await active_match_attempt(session, matching[1], lock=False) if matching else None
        ),
        legacy_source_count=await legacy_interface_source_count(session, requirement_id),
    )
