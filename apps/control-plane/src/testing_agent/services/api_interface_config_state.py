"""Requirement-level status shared by the panorama and interface configuration."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, cast

from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.config import get_settings
from testing_agent.domain.api_interface_match import MATCH_STAGE, MATCH_TYPE
from testing_agent.repositories.api_interface_config import (
    active_match_attempt,
    latest_configuration_attempt_status,
    legacy_interface_source_count,
)
from testing_agent.repositories.generation_candidate_storage import candidate_stage_scope
from testing_agent.repositories.generation_schema import candidate_schema_installed
from testing_agent.schemas.requirement_design import DesignKind

LegacySourceState = Literal["none", "unique", "ambiguous"]
AutoCaptureBlockedReason = Literal["disabled", "stage_active", "ambiguous_legacy_source"]


@dataclass(frozen=True)
class InterfaceConfigurationState:
    unified_enabled: bool
    match_enabled: bool
    latest_capture: tuple[str, str, str, datetime] | None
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
    return InterfaceConfigurationState(
        unified_enabled=settings.unified_config_enabled,
        match_enabled=settings.enabled,
        latest_capture=await latest_configuration_attempt_status(session, requirement_id),
        active_match_id=(
            await active_match_attempt(session, matching[1], lock=False) if matching else None
        ),
        legacy_source_count=await legacy_interface_source_count(session, requirement_id),
    )
