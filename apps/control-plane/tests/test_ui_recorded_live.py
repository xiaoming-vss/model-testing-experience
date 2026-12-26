"""Tests for recorded UI live preview Redis/SSE transport and route auth."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from testing_agent.core.config import get_settings
from testing_agent.schemas.ui_recorded_live import (
    LiveBox,
    LiveViewport,
    UiRecordedLiveFrameInput,
    UiRecordedLivePhaseInput,
    UiRecordedLivePreviewRequest,
    UiRecordedLiveStepInput,
)
from testing_agent.services.ui_recorded_live_stream import (
    publish_recorded_live_completed,
    publish_recorded_live_preview,
    stream_recorded_live_preview,
)


class _FakePipeline:
    def __init__(self, redis: _FakeRedis) -> None:
        self._redis = redis
        self._ops: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    async def __aenter__(self) -> _FakePipeline:
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None

    def set(self, key: str, value: str, ex: int | None = None) -> None:
        self._ops.append(("set", (key, value), {"ex": ex}))

    def delete(self, key: str) -> None:
        self._ops.append(("delete", (key,), {}))

    def publish(self, channel: str, message: str) -> None:
        self._ops.append(("publish", (channel, message), {}))

    async def execute(self) -> list[Any]:
        for name, args, _kwargs in self._ops:
            if name == "set":
                self._redis.store[args[0]] = args[1]
            elif name == "delete":
                self._redis.store.pop(args[0], None)
            elif name == "publish":
                self._redis.published.append((args[0], args[1]))
                for sub in self._redis.subscribers.get(args[0], []):
                    sub.append({"type": "message", "data": args[1]})
        return []


class _FakePubSub:
    def __init__(self, redis: _FakeRedis) -> None:
        self._redis = redis
        self._channel = ""
        self._queue: list[dict[str, Any]] = []

    async def subscribe(self, channel: str) -> None:
        self._channel = channel
        self._redis.subscribers.setdefault(channel, []).append(self._queue)
        self._queue.insert(0, {"type": "subscribe", "channel": channel})

    async def get_message(
        self, *, ignore_subscribe_messages: bool = False, timeout: float = 1
    ) -> dict[str, Any] | None:
        while self._queue:
            msg = self._queue.pop(0)
            if ignore_subscribe_messages and msg.get("type") == "subscribe":
                continue
            return msg
        return None

    async def aclose(self) -> None:
        subs = self._redis.subscribers.get(self._channel, [])
        if self._queue in subs:
            subs.remove(self._queue)


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.published: list[tuple[str, str]] = []
        self.subscribers: dict[str, list[list[dict[str, Any]]]] = {}

    def pipeline(self, transaction: bool = False) -> _FakePipeline:
        return _FakePipeline(self)

    async def pubsub_numsub(self, channel: str) -> list[tuple[str, int]]:
        return [(channel, len(self.subscribers.get(channel, [])))]

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def mget(self, *keys: str) -> list[str | None]:
        return [self.store.get(k) for k in keys]

    def pubsub(self) -> _FakePubSub:
        return _FakePubSub(self)

    async def aclose(self) -> None:
        return None


class _FakeRequest:
    def __init__(self, settings: Any) -> None:
        self.app = type("App", (), {"state": type("State", (), {"settings": settings})()})()

    async def is_disconnected(self) -> bool:
        return False


def test_live_preview_publish_sanitizes_encrypts_and_streams_sse(monkeypatch) -> None:
    from dataclasses import replace

    fake = _FakeRedis()
    settings = replace(get_settings(), test_run_redis_url="redis://127.0.0.1:16379/0")
    monkeypatch.setattr(
        "testing_agent.services.ui_recorded_live_stream.get_settings",
        lambda: settings,
    )
    monkeypatch.setattr(
        "testing_agent.services.ui_recorded_live_stream.notification_client",
        lambda url, timeout: fake,
    )
    monkeypatch.setattr(
        "testing_agent.services.ui_recorded_live_stream.Redis.from_url",
        lambda *args, **kwargs: fake,
    )

    async def scenario() -> None:
        # No viewer yet -> idle interval, cached encrypted in Redis.
        ack_idle = await publish_recorded_live_preview(
            "att-1",
            UiRecordedLivePreviewRequest(
                kind="phase",
                phase=UiRecordedLivePhaseInput(
                    phase="exploring",
                    caseIndex=1,
                    totalCases=2,
                    functionCaseId="fc-1",
                    functionCaseTitle="校验标注说明",
                ),
            ),
        )
        assert ack_idle == {"hasViewers": False, "suggestedIntervalMs": 3000}

        # Frame strips credentials, query/fragment, long path tokens and encrypts payload.
        await publish_recorded_live_preview(
            "att-1",
            UiRecordedLivePreviewRequest(
                kind="frame",
                frame=UiRecordedLiveFrameInput(
                    mime="image/jpeg",
                    data="abc123",
                    width=1280,
                    height=720,
                    deviceWidth=1280,
                    deviceHeight=720,
                    currentUrl="https://alice:topsecret@test.example.com:8443/callback/eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.payload.sig?token=secret#hash",
                ),
            ),
        )
        raw_frame = fake.store["mtx:ui-live:frame:att-1"]
        assert "secret" not in raw_frame
        assert "topsecret" not in raw_frame
        assert "abc123" not in raw_frame

        # Step with masked=True redacts displayValue, and different repairRound stays distinct.
        await publish_recorded_live_preview(
            "att-1",
            UiRecordedLivePreviewRequest(
                kind="step",
                step=UiRecordedLiveStepInput(
                    phase="exploring",
                    functionCaseId="fc-1",
                    repairRound=0,
                    stepOrder=2,
                    stepName="输入密码",
                    keyword="input",
                    locatorType="placeholder",
                    locatorValue="密码",
                    displayValue="plain-secret",
                    status="running",
                    box=LiveBox(x=10, y=20, width=200, height=36),
                    viewport=LiveViewport(width=1280, height=720),
                    masked=True,
                ),
            ),
        )
        await publish_recorded_live_preview(
            "att-1",
            UiRecordedLivePreviewRequest(
                kind="step",
                step=UiRecordedLiveStepInput(
                    phase="exploring",
                    functionCaseId="fc-1",
                    repairRound=1,
                    stepOrder=2,
                    stepName="输入密码（修复）",
                    keyword="input",
                    status="passed",
                    masked=True,
                ),
            ),
        )

        # Open SSE stream -> gets snapshot, then active viewers bumps publish rate to 250ms.
        response = await stream_recorded_live_preview(
            _FakeRequest(settings), "att-1", initial_active=True
        )
        iterator = response.body_iterator
        first = await anext(iterator)
        assert isinstance(first, str) and first.startswith("event: snapshot\ndata: ")
        snap = json.loads(first.split("data: ", 1)[1])
        assert snap["phase"] == "exploring"
        assert snap["currentUrl"] == "https://test.example.com:8443/callback/<redacted>"
        assert snap["frame"]["data"] == "abc123"
        assert len(snap["steps"]) == 2
        assert snap["steps"][0]["displayValue"] == "••••"
        assert snap["steps"][0]["box"] == {"x": 10.0, "y": 20.0, "width": 200.0, "height": 36.0}

        ack_active = await publish_recorded_live_preview(
            "att-1",
            UiRecordedLivePreviewRequest(
                kind="step",
                step=UiRecordedLiveStepInput(
                    phase="exploring",
                    functionCaseId="fc-1",
                    stepOrder=2,
                    stepName="输入密码",
                    keyword="input",
                    status="passed",
                    durationMs=180,
                    masked=True,
                ),
            ),
        )
        assert ack_active == {"hasViewers": True, "suggestedIntervalMs": 250}

        second = await anext(iterator)
        assert second.startswith("event: step\ndata: ")
        step_evt = json.loads(second.split("data: ", 1)[1])
        assert step_evt["status"] == "passed"
        assert step_evt["durationMs"] == 180

        await publish_recorded_live_completed("att-1", "success")
        assert "mtx:ui-live:frame:att-1" not in fake.store
        third = await anext(iterator)
        assert third.startswith("event: completed\ndata: ")
        assert json.loads(third.split("data: ", 1)[1]) == {
            "attemptId": "att-1",
            "status": "success",
        }

    asyncio.run(scenario())
