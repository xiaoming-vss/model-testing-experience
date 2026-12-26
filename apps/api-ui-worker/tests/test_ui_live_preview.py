"""Tests for ai_draft_replay CDP screencast and step bounding-box live preview."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from test_worker.contracts.types import UiStepDefinition
from test_worker.ui.live_preview import UiReplayLivePreview
from test_worker.ui.step_executor import StepExecutionContext, StepExecutor


class _FakeCdpSession:
    def __init__(self) -> None:
        self.handlers: dict[str, Any] = {}
        self.sent: list[tuple[str, dict[str, Any] | None]] = []
        self.detached = False

    def on(self, event: str, handler: Any) -> None:
        self.handlers[event] = handler

    async def send(
        self, method: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self.sent.append((method, params))
        return {}

    async def detach(self) -> None:
        self.detached = True


class _FakeControlPlaneClient:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def report_ui_live_preview(
        self, task_id: str, run_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        if self.fail:
            raise RuntimeError("network down")
        self.calls.append((task_id, run_id, payload))
        return {"hasViewers": True, "suggestedIntervalMs": 200}


def test_replay_live_preview_streams_cdp_frames_and_masks_secret_steps() -> None:
    async def scenario() -> None:
        client = _FakeControlPlaneClient()
        cdp = _FakeCdpSession()
        context = MagicMock()
        context.new_cdp_session = AsyncMock(return_value=cdp)

        locator = MagicMock()
        locator.bounding_box = AsyncMock(
            return_value={"x": 40, "y": 80, "width": 180, "height": 36}
        )
        locator.get_attribute = AsyncMock(return_value="password")
        locator.fill = AsyncMock()
        page = MagicMock()
        page.url = "https://test.example.com/login"
        page.viewport_size = {"width": 1280, "height": 720}
        page.get_by_placeholder = MagicMock(return_value=locator)

        preview = UiReplayLivePreview(client, "task-1", "run-1", "fc-1")
        await preview.start(context, page)

        assert any(method == "Page.startScreencast" for method, _ in cdp.sent)

        # Simulate CDP frame arrival while unmasked -> acked and forwarded
        handler = cdp.handlers["Page.screencastFrame"]
        handler(
            {
                "sessionId": 7,
                "data": "anBlZw==",
                "metadata": {"deviceWidth": 1280, "deviceHeight": 720},
            }
        )
        await asyncio.sleep(0.05)
        assert ("Page.screencastFrameAck", {"sessionId": 7}) in cdp.sent

        # Execute a secret input step -> bounding box sent, value masked as bullets
        class _SecretValues(dict):
            secret_names = {"pwd"}

        resolver = MagicMock()
        resolver.resolve = AsyncMock(return_value=_SecretValues(pwd="super-secret"))
        exec_ctx = StepExecutionContext(
            page=page,
            artifact_dir="",
            default_step_timeout_ms=5000,
            variables=resolver,
            task_id="task-1",
            live_preview=preview,
        )
        step = UiStepDefinition(
            keyword="input",
            order_no=2,
            step_name="输入密码",
            locator_type="placeholder",
            locator_value="密码",
            operation_value="{{pwd}}",
        )
        result = await StepExecutor().execute(step, 2, exec_ctx)
        assert result.success is True
        await asyncio.sleep(0.05)
        await preview.stop()

        assert any(method == "Page.stopScreencast" for method, _ in cdp.sent)
        assert cdp.detached is True

        kinds = [payload["kind"] for _, _, payload in client.calls]
        assert "frame" in kinds
        step_events = [
            payload["step"]
            for _, _, payload in client.calls
            if payload["kind"] == "step"
        ]
        assert len(step_events) == 2
        assert step_events[0]["status"] == "running"
        assert step_events[1]["status"] == "passed"
        for evt in step_events:
            assert evt["phase"] == "replaying"
            assert evt["masked"] is True
            assert evt["displayValue"] == "••••"
            assert evt["box"] == {"x": 40.0, "y": 80.0, "width": 180.0, "height": 36.0}
            assert "super-secret" not in str(evt)

    asyncio.run(scenario())


def test_replay_live_preview_upload_failure_never_breaks_step_execution() -> None:
    async def scenario() -> None:
        client = _FakeControlPlaneClient(fail=True)
        cdp = _FakeCdpSession()
        context = MagicMock()
        context.new_cdp_session = AsyncMock(return_value=cdp)

        locator = MagicMock()
        locator.bounding_box = AsyncMock(return_value=None)
        locator.click = AsyncMock()
        page = MagicMock()
        page.url = "https://test.example.com/"
        page.viewport_size = {"width": 1280, "height": 720}
        page.get_by_text = MagicMock(return_value=locator)

        preview = UiReplayLivePreview(client, "task-2", "run-2", "fc-2")
        await preview.start(context, page)
        exec_ctx = StepExecutionContext(
            page=page,
            artifact_dir="",
            default_step_timeout_ms=5000,
            task_id="task-2",
            live_preview=preview,
        )
        step = UiStepDefinition(
            keyword="click",
            order_no=1,
            step_name="点击按钮",
            locator_type="text",
            locator_value="提交",
        )
        result = await StepExecutor().execute(step, 1, exec_ctx)
        assert result.success is True
        await asyncio.sleep(0.05)
        await preview.stop()

    asyncio.run(scenario())
