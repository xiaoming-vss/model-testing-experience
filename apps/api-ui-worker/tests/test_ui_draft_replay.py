import asyncio
from pathlib import Path
from unittest.mock import ANY, AsyncMock, MagicMock, Mock

import pytest

from test_worker.contracts.parsing import parse_snapshot_response, parse_ui_task
from test_worker.contracts.types import WorkerConfig
from test_worker.control_plane.client import ControlPlaneClient
from test_worker.ui.case_runner import UiCaseRunner
from test_worker.ui.variables import StepVariableResolver


@pytest.mark.parametrize("case_id", [None, "", "case-1"])
def test_case_debug_identity(case_id):
    task = parse_ui_task(
        {"taskType": "case_debug", "taskId": "t", "runId": "r", "caseId": case_id}
    )
    snapshot = parse_snapshot_response(
        {
            "taskType": task.task_type,
            "caseRun": {"runId": "r", "case": {"caseId": case_id}},
        },
        default_task_id=task.task_id,
    ).case_run
    assert snapshot is not None
    assert snapshot.task_id == task.task_id == "t"
    assert snapshot.run_id == task.run_id == "r"
    assert snapshot.case.case_id == task.case_id == (case_id or "")


def test_only_accepted_draft_writes_shadow_environment_for_one_run():
    client = Mock()
    client.resolve_ui_run_variables.return_value = {
        "values": {"token": "shared"},
        "secretNames": ["token"],
    }
    client.write_ui_run_variables.side_effect = [
        {"results": [{"success": True}]},
        {"results": [{"success": True}]},
        {"results": [{"success": False}]},
        {"results": [{"success": True}]},
    ]

    async def run():
        draft = StepVariableResolver(client, "t", "r", draft_replay=True)
        await draft.write("token", "first")
        await draft.write("token", "")
        with pytest.raises(ValueError, match="变量写回失败"):
            await draft.write("token", "rejected")
        values = await draft.resolve(["token"])
        assert values == {"token": ""}
        assert values.secret_names == {"token"}
        other = StepVariableResolver(client, "t2", "r2", draft_replay=True)
        assert await other.resolve(["token"]) == {"token": "shared"}
        regular = StepVariableResolver(client, "t3", "r3")
        await regular.write("token", "old")
        assert await regular.resolve(["token"]) == {"token": "shared"}
        client.resolve_ui_run_variables.return_value = {"missing": ["token", "unknown"]}
        with pytest.raises(ValueError, match="不存在：unknown$"):
            await draft.resolve(["token", "unknown"])

    asyncio.run(run())


@pytest.mark.parametrize("case_id", [None, ""])
def test_draft_replay_steps_and_failure_artifacts(case_id, tmp_path, monkeypatch):
    target = {"locatorType": "css", "locatorValue": "#record"}
    steps = [
        {"keyword": "open", "operationValue": "{{baseUrl}}/records"},
        {"keyword": "reload"},
        {
            "keyword": "click",
            **target,
            "saveTo": [{"name": "record", "source": "text"}],
        },
        {"keyword": "dblclick", **target},
        {"keyword": "clear", **target},
        {
            "keyword": "input",
            "locatorType": "css",
            "locatorValue": "#login",
            "operationValue": "{{record}}:{{password}}",
        },
        {"keyword": "press", **target, "operationValue": "Enter"},
        {"keyword": "wait_text", **target, "operationValue": "{{record}}"},
        {"keyword": "assert_text", **target, "operationValue": "{{record}}"},
        {"keyword": "assert_visible", **target, "operationValue": 500},
        {"keyword": "assert_hidden", **target, "operationValue": "500"},
        {"keyword": "sleep", "operationValue": 10},
        {"keyword": "screenshot"},
        {"keyword": "assert_url", "operationValue": "/missing"},
    ]
    snapshot = parse_snapshot_response(
        {
            "taskType": "case_debug",
            "caseRun": {
                "taskId": "task",
                "runId": "run",
                "aiAttemptId": "attempt",
                "suite": {"screenshotPolicy": "on_failure"},
                "case": {
                    "caseId": case_id,
                    "stepsJson": [
                        dict(step, orderNo=i) for i, step in enumerate(steps, 1)
                    ],
                },
            },
        }
    ).case_run
    assert snapshot is not None

    def save_artifact(*, path, **kwargs):
        Path(path).write_bytes(b"artifact")

    manager = MagicMock()
    browser = AsyncMock()
    manager.__aenter__.return_value.chromium.launch = AsyncMock(return_value=browser)
    monkeypatch.setattr("test_worker.ui.case_runner.async_playwright", lambda: manager)
    context = browser.new_context.return_value
    context.tracing.stop.side_effect = save_artifact
    page = context.new_page.return_value
    page.url = "https://app.test/records"
    page.screenshot.side_effect = save_artifact
    record, login = AsyncMock(), AsyncMock()
    record.count.return_value = 1
    record.text_content.return_value = "extracted"
    page.locator = Mock(side_effect={"#record": record, "#login": login}.__getitem__)

    config = WorkerConfig(
        "poll",
        "worker",
        "https://cp.test",
        "",
        100,
        5000,
        1000,
        str(tmp_path),
        True,
        "",
    )
    storage = MagicMock()
    monkeypatch.setattr("test_worker.control_plane.artifacts.httpx.Client", storage)
    client = ControlPlaneClient(config)
    environment = {"baseUrl": "https://app.test", "password": "secret"}
    writes = []
    reports = {}

    def request(method, endpoint, body, **kwargs):
        if endpoint.endswith("variables:resolve"):
            names = body["names"]
            return {
                "values": {k: environment[k] for k in names if k in environment},
                "missing": [k for k in names if k not in environment],
                "secretNames": [k for k in names if k == "password"],
            }
        if endpoint.endswith("variables:write"):
            writes.extend(body["items"])
            return {"results": [{"name": "record", "created": True}]}
        assert endpoint.startswith("/internal/ui-worker/tasks/task/")
        if endpoint.endswith("/uploads"):
            return {
                "fileId": body["filename"],
                "upload": {"url": "https://s3.test", "fields": {}},
            }
        if endpoint.endswith("/complete"):
            return {"path": f"/v1/files/{endpoint.split('/')[-2]}/download"}
        reports[endpoint.split("/")[-1]] = body

    monkeypatch.setattr(client, "_request", request)
    result = asyncio.run(UiCaseRunner(config, client).run(snapshot))
    assert result.status == "failed" and "/missing" in result.error_message
    assert [s.success for s in result.step_results] == [True] * 13 + [False]
    page.goto.assert_awaited_once_with(
        page.url, timeout=20000, wait_until="domcontentloaded"
    )
    page.reload.assert_awaited_once_with(timeout=20000, wait_until="domcontentloaded")
    login.fill.assert_awaited_once_with("extracted:secret", timeout=ANY)
    assert writes == [{"name": "record", "value": "extracted", "orderNo": 3}]
    assert result.step_results[2].save_results[0]["value"] == "extracted"
    assert result.step_results[5].used_variables[-1]["secret"] is True
    assert [Path(c.kwargs["path"]).name for c in page.screenshot.await_args_list] == [
        "step-13.png",
        "step-14-failed.png",
    ]
    for call in page.screenshot.await_args_list:
        assert call.kwargs["mask"] == [login]
    context.tracing.start.assert_awaited_once_with(screenshots=True, snapshots=True)
    context.tracing.stop.assert_awaited_once_with(path=str(tmp_path / "run/trace.zip"))
    client.report_task_completed("task", result)
    completed = reports["completed"]
    assert completed["caseId"] == ""
    assert completed["tracePath"] == "/v1/files/trace.zip/download"
    for report in (reports["steps"], completed):
        assert (
            report["stepResults"][-1]["screenshotPath"]
            == "/v1/files/step-14-failed.png/download"
        )
    assert not list((tmp_path / "run").iterdir())
