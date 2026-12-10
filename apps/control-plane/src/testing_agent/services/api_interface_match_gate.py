"""Server admission policy for match and matched generation tasks."""

from typing import Any

from testing_agent.core.config import get_settings
from testing_agent.core.errors import AppError
from testing_agent.domain.api_interface_match import (
    CAPTURE_CAPABILITY,
    CAPTURE_MODE,
    CAPTURE_SKILL,
    CONTEXT_VERSION,
    MATCH_CAPABILITY,
    MATCH_TYPE,
)


def disabled_match_capabilities() -> frozenset[str]:
    settings = get_settings().api_interface_match
    if not settings.enabled:
        return frozenset({MATCH_CAPABILITY, CAPTURE_CAPABILITY, CONTEXT_VERSION})
    return frozenset() if settings.generation_enabled else frozenset({CONTEXT_VERSION})


def require_match_capability(capability: str) -> None:
    if capability in disabled_match_capabilities():
        raise AppError(
            409,
            "接口匹配阶段暂未启用",
            409,
            {"reason": "api_interface_match_disabled", "capability": capability},
        )


def required_capability(task_type: str, snapshot: dict[str, Any]) -> str | None:
    if task_type == MATCH_TYPE:
        frozen = (snapshot.get("source") or {}).get("apiMatchInput") or {}
        if frozen.get("matchMode") == CAPTURE_MODE and frozen.get("skillName") == CAPTURE_SKILL:
            return CAPTURE_CAPABILITY
        return MATCH_CAPABILITY
    if (
        task_type == "api_case_generate"
        and (snapshot.get("source") or {}).get("apiMatchContext") is not None
    ):
        return CONTEXT_VERSION
    return None
