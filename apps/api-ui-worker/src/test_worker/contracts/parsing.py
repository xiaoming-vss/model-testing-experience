"""Single parsers for UI tasks, snapshots and control-plane snapshot wrappers.

Control-plane responses allow additive fields. These parsers read only the
declared protocol keys, ignore unknown fields, and apply the existing defaults
for missing values. Polling and offline ``once`` mode both use this module so a
snapshot shape cannot silently diverge between the two entry points.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .types import (
    ScreenshotPolicy,
    UiCaseRunSnapshot,
    UiCaseSnapshot,
    UiStepDefinition,
    UiSuiteRunItemSnapshot,
    UiSuiteSnapshot,
    UiTaskType,
    UiTestSuiteRunSnapshot,
    UiWorkerTask,
    UiWorkerTaskSnapshotResponse,
)


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _ui_task_type(value: object) -> UiTaskType:
    if value == "suite_run" or value == "case_debug":
        return value
    raise ValueError("未知 UI 任务类型")


def parse_ui_task(data: Mapping[str, Any]) -> UiWorkerTask:
    """Parse a UI claim response into the single task model."""
    return UiWorkerTask(
        task_id=str(data.get("taskId", "")),
        task_type=_ui_task_type(data.get("taskType")),
        run_id=str(data.get("runId", "")),
        case_id=str(data.get("caseId") or ""),
        lease_seconds=int(data.get("leaseSeconds", 0) or 0),
    )


def parse_snapshot_response(
    data: Mapping[str, Any],
    *,
    default_task_id: str = "",
    default_screenshot_policy: ScreenshotPolicy | None = None,
) -> UiWorkerTaskSnapshotResponse:
    """Parse the response returned by the UI snapshot endpoint."""
    task_type = _ui_task_type(data.get("taskType"))
    case_run = None
    suite_run = None
    if task_type == "case_debug" and isinstance(data.get("caseRun"), Mapping):
        case_run = parse_case_run_snapshot(
            _mapping(data["caseRun"]),
            default_task_id=default_task_id,
            default_screenshot_policy=default_screenshot_policy,
        )
    elif task_type == "suite_run" and isinstance(data.get("suiteRun"), Mapping):
        suite_run = parse_suite_run_snapshot(
            _mapping(data["suiteRun"]),
            default_task_id=default_task_id,
            default_screenshot_policy=default_screenshot_policy,
        )
    return UiWorkerTaskSnapshotResponse(
        task_type=task_type,
        case_run=case_run,
        suite_run=suite_run,
    )


def parse_case_run_snapshot(
    data: Mapping[str, Any] | None,
    *,
    default_task_id: str = "",
    default_screenshot_policy: ScreenshotPolicy | None = None,
) -> UiCaseRunSnapshot | None:
    """Parse a case snapshot, ignoring unknown control-plane fields."""
    if not data:
        return None

    case_data = _mapping(data.get("case"))
    return UiCaseRunSnapshot(
        task_id=str(data.get("taskId") or default_task_id or ""),
        run_id=str(data.get("runId") or ""),
        case=_parse_case(case_data),
        suite=_parse_suite(data, default_screenshot_policy),
        trigger_type=str(data.get("triggerType") or ""),
        function_case_id=str(data.get("functionCaseId") or ""),
    )


def parse_suite_run_snapshot(
    data: Mapping[str, Any] | None,
    *,
    default_task_id: str = "",
    default_screenshot_policy: ScreenshotPolicy | None = None,
) -> UiTestSuiteRunSnapshot | None:
    """Parse a suite snapshot, ignoring unknown control-plane fields."""
    if not data:
        return None

    items = []
    for item_data in data.get("items", []):
        item = _mapping(item_data)
        case_data = _mapping(item.get("case"))
        items.append(
            UiSuiteRunItemSnapshot(
                item_id=str(item.get("itemId", "")),
                continue_on_failure=bool(item.get("continueOnFailure", False)),
                case=_parse_case(case_data),
            )
        )
    return UiTestSuiteRunSnapshot(
        task_id=str(data.get("taskId") or default_task_id or ""),
        run_id=str(data.get("runId") or data.get("suiteRunId") or ""),
        items=items,
        suite=_parse_suite(data, default_screenshot_policy),
    )


def _parse_case(case_data: Mapping[str, Any]) -> UiCaseSnapshot:
    return UiCaseSnapshot(
        case_id=str(case_data.get("caseId") or ""),
        enabled=case_data.get("enabled"),
        order_no=case_data.get("orderNo"),
        steps_json=case_data.get("stepsJson"),
        steps=_parse_steps(case_data),
    )


def validate_step_metadata(raw: Mapping[str, Any], index: int) -> None:
    if "dataBindings" in raw or "sourceRefs" in raw:
        raise ValueError(
            f"步骤 {index} 仍含补全草稿元数据，请先补齐并导入，禁止直接执行"
        )
    if raw.get("missingFields", []) != []:
        raise ValueError(f"步骤 {index} 的 missingFields 尚未补齐，禁止执行")


def parse_step_definition(raw: Mapping[str, Any], index: int) -> UiStepDefinition:
    """Read one camelCase step payload; ``index`` is its 1-based position in messages."""
    validate_step_metadata(raw, index)
    save_to = raw.get("saveTo")
    if save_to is not None and (
        not isinstance(save_to, list)
        or not all(isinstance(item, dict) for item in save_to)
    ):
        raise ValueError(f"步骤 {index} 的 saveTo 必须是对象数组")
    keyword = str(raw.get("keyword") or "")
    operation = raw.get("operationValue")
    # Recorded waits may carry integer milliseconds instead of a template.
    if (
        keyword in {"sleep", "assert_visible", "assert_hidden"}
        and type(operation) is int
    ):
        operation = str(operation)
    return UiStepDefinition(
        keyword=keyword,
        order_no=raw.get("orderNo"),
        step_name=raw.get("stepName"),
        locator_type=raw.get("locatorType"),
        locator_value=raw.get("locatorValue"),
        operation_value=operation,
        expect_value=raw.get("expectValue"),
        timeout_ms=raw.get("timeoutMs"),
        continue_on_failure=raw.get("continueOnFailure"),
        enabled=raw.get("enabled"),
        comparator=raw.get("comparator"),
        save_to=save_to,
        test_data_file=raw.get("testDataFile"),
    )


def _parse_steps(case_data: Mapping[str, Any]) -> list[UiStepDefinition] | None:
    raw_steps = case_data.get("steps")
    if raw_steps is None:
        return None
    if not isinstance(raw_steps, list) or not all(
        isinstance(raw, Mapping) for raw in raw_steps
    ):
        raise ValueError("case.steps 必须是对象数组")
    return [
        parse_step_definition(raw, index) for index, raw in enumerate(raw_steps, 1)
    ] or None


def _parse_suite(
    data: Mapping[str, Any], default_screenshot_policy: ScreenshotPolicy | None
) -> UiSuiteSnapshot | None:
    suite_data = _mapping(data.get("suite"))
    if not suite_data:
        return None
    return UiSuiteSnapshot(
        headless=suite_data.get("headless"),
        slow_mo_ms=suite_data.get("slowMoMs"),
        viewport_width=suite_data.get("viewportWidth"),
        viewport_height=suite_data.get("viewportHeight"),
        default_step_timeout_ms=suite_data.get("defaultStepTimeoutMs"),
        screenshot_policy=suite_data.get("screenshotPolicy", default_screenshot_policy),
    )
