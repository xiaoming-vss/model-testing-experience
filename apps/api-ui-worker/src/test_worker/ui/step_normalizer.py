"""Normalize UI case step payloads at the runner boundary."""

from __future__ import annotations

from ..contracts.parsing import parse_step_definition, validate_step_metadata
from ..contracts.types import UiCaseSnapshot, UiStepDefinition


def normalize_case_steps(case: UiCaseSnapshot) -> list[UiStepDefinition]:
    """Prefer explicit steps and fall back to the camelCase stepsJson payload."""
    if case.steps:
        if isinstance(case.steps_json, list):
            for index, raw in enumerate(case.steps_json, 1):
                if isinstance(raw, dict):
                    validate_step_metadata(raw, index)
        for index, step in enumerate(case.steps, 1):
            if step.missing_fields:
                raise ValueError(f"步骤 {index} 的 missingFields 尚未补齐，禁止执行")
        return case.steps

    steps_json = case.steps_json
    if steps_json is not None and not isinstance(steps_json, list):
        raise ValueError("case.steps_json 必须是数组")
    if not steps_json:
        return []

    if not all(isinstance(step, dict) for step in steps_json):
        raise ValueError("case.steps_json 的每个步骤必须是对象")

    return [
        parse_step_definition(step, index) for index, step in enumerate(steps_json, 1)
    ]


def enabled_case_steps(case: UiCaseSnapshot) -> list[UiStepDefinition]:
    """Validate before filtering and preserve input order for equal step numbers."""
    return sorted(
        (step for step in normalize_case_steps(case) if step.enabled is not False),
        key=lambda step: step.order_no or 0,
    )
