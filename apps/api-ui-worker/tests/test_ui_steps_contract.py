import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from test_worker.contracts.types import (
    UiCaseSnapshot,
    UiStepDefinition,
    UiStepRunResult,
)
from test_worker.control_plane.client import ExecutionLeaseLost
from test_worker.ui.step_executor import (
    StepExecutionContext,
    StepExecutionFailure,
    StepExecutor,
)
from test_worker.ui.step_normalizer import enabled_case_steps
from test_worker.ui.step_sequence import execute_steps


def test_runner_filters_and_stably_sorts_json_steps():
    case = UiCaseSnapshot(
        "case",
        "Login",
        steps_json=[
            {"orderNo": 2, "keyword": "click"},
            {"orderNo": 1, "keyword": "open"},
            {"orderNo": 2, "keyword": "input"},
            {"orderNo": 3, "keyword": "clear", "enabled": False},
        ],
    )
    assert [step.keyword for step in enabled_case_steps(case)] == [
        "open",
        "click",
        "input",
    ]


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ('[{"orderNo":1,"keyword":"open"}]', "case.steps_json 必须是数组"),
        (["open"], "每个步骤必须是对象"),
    ],
)
def test_runner_rejects_invalid_json_steps(raw, message):
    with pytest.raises(ValueError, match=message):
        enabled_case_steps(UiCaseSnapshot("case", "Login", steps_json=raw))


def test_runner_prefers_explicit_steps_before_validating_legacy_steps_json():
    step = UiStepDefinition(keyword="click", order_no=1)
    case = UiCaseSnapshot(
        "case", "Login", steps=[step], steps_json='[{"keyword":"open"}]'
    )
    assert enabled_case_steps(case) == [step]


@pytest.mark.parametrize("item_id", [None, "suite-item"])
@pytest.mark.parametrize("resume", [False, True])
def test_step_failure_keeps_evidence_and_reports_progress(item_id, resume):
    client = Mock()
    context = StepExecutionContext(
        Mock(), "artifacts", 5000, file_client=client, task_id="task"
    )
    executor = AsyncMock(spec=StepExecutor)
    executor.execute.side_effect = [
        StepExecutionFailure("", save_results=[{"name": "id"}]),
        UiStepRunResult(2, "next", "click", "success", True, "start", "end", 1),
    ]
    executor.capture_failure_screenshot.return_value = "failed.png"
    executor.capture_step_screenshot.return_value = "next.png"
    steps = [
        UiStepDefinition("open", continue_on_failure=resume),
        UiStepDefinition("click"),
    ]
    results = []
    failure = asyncio.run(
        execute_steps(
            executor, context, steps, results, "after_each_step", item_id=item_id
        )
    )
    assert failure == ""
    assert [r.screenshot_path for r in results] == (
        ["failed.png", "next.png"] if resume else ["failed.png"]
    )
    assert results[0].save_results == [{"name": "id"}]
    calls = client.report_ui_steps.call_args_list
    assert all(call.args[:2] == ("task", item_id) for call in calls)
    assert [call.args[2][-1]["status"] for call in calls] == (
        ["running", "failed", "running", "success"] if resume else ["running", "failed"]
    )


@pytest.mark.parametrize("during_capture", [False, True])
def test_lease_loss_stops_even_when_continue_on_failure_is_enabled(during_capture):
    executor = AsyncMock(spec=StepExecutor)
    executor.execute.side_effect = (
        ValueError() if during_capture else ExecutionLeaseLost()
    )
    executor.capture_failure_screenshot.side_effect = ExecutionLeaseLost()
    context = StepExecutionContext(Mock(), "artifacts", 5000)
    steps = [
        UiStepDefinition("open", continue_on_failure=True),
        UiStepDefinition("click"),
    ]
    results = []
    with pytest.raises(ExecutionLeaseLost):
        asyncio.run(execute_steps(executor, context, steps, results, "on_failure"))
    executor.execute.assert_awaited_once()
    assert not results
