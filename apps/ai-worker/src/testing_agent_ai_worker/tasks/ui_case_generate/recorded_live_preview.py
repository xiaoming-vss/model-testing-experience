"""Forward in-process recording events and coalesced browser frames to the control plane."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from contextlib import suppress
from typing import Any

import httpx

from testing_agent_ai_worker.platform.http_client import PlatformHttpClient
from testing_agent_ai_worker.platform.task_reads import post_optional_preview

_DEFAULT_INTERVAL_MS = 500
_MIN_INTERVAL_MS = 200
_MAX_INTERVAL_MS = 5000
_MAX_EVENT_QUEUE = 64


class RecordedLivePreview:
    """Upload preview events without blocking recording."""

    def __init__(
        self,
        client: PlatformHttpClient | None,
        url: str,
        clean: Callable[[Any], Any],
    ) -> None:
        self._client = client
        self._url = (url or "").strip()
        self._clean = clean
        self._frame_task: asyncio.Task[None] | None = None
        self._event_task: asyncio.Task[None] | None = None
        self._pending_frame: dict[str, Any] | None = None
        self._frame_ready = asyncio.Event()
        self._events: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=_MAX_EVENT_QUEUE)
        self._interval_ms = _DEFAULT_INTERVAL_MS
        self._last_frame_sent = 0.0
        self._closed = False

    @property
    def enabled(self) -> bool:
        return bool(self._client and self._url)

    async def __aenter__(self) -> RecordedLivePreview:
        if not self.enabled:
            return self
        self._frame_task = asyncio.create_task(self._frame_loop())
        self._event_task = asyncio.create_task(self._event_loop())
        return self

    async def __aexit__(self, *exc: Any) -> None:
        self._closed = True
        self._frame_ready.set()
        for task in (self._frame_task, self._event_task):
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await task

    def _enqueue_event(self, payload: dict[str, Any]) -> None:
        if not self.enabled or self._closed:
            return
        if self._events.full():
            with suppress(asyncio.QueueEmpty):
                self._events.get_nowait()
        with suppress(asyncio.QueueFull):
            self._events.put_nowait(payload)

    def _enqueue_frame(self, payload: dict[str, Any]) -> None:
        if not self.enabled or self._closed:
            return
        self._pending_frame = payload
        self._frame_ready.set()

    def emit_phase(
        self,
        phase: str,
        *,
        case_index: int = 0,
        total_cases: int = 0,
        function_case_id: str = "",
        function_case_title: str = "",
        repair_round: int = 0,
        message: str = "",
    ) -> None:
        self._enqueue_event(
            {
                "kind": "phase",
                "phase": {
                    "phase": phase,
                    "caseIndex": case_index,
                    "totalCases": total_cases,
                    "functionCaseId": function_case_id,
                    "functionCaseTitle": self._clean(function_case_title),
                    "repairRound": repair_round,
                    "message": self._clean(message),
                    "ts": time.time(),
                },
            }
        )

    def emit_frame(self, frame: dict[str, Any]) -> None:
        self._enqueue_frame(
            {"kind": "frame", "frame": dict(frame, currentUrl=self._clean(frame["currentUrl"]))}
        )

    def emit_step(self, step_payload: dict[str, Any]) -> None:
        cleaned = self._clean(step_payload)
        if cleaned.get("masked"):
            cleaned["displayValue"] = "••••"
        self._enqueue_event({"kind": "step", "step": cleaned})

    async def _post(self, payload: dict[str, Any]) -> None:
        if not self.enabled or self._client is None:
            return
        try:
            response = await asyncio.to_thread(
                post_optional_preview, self._client, self._url, payload
            )
            if isinstance(response, dict):
                suggested = response.get("suggestedIntervalMs")
                if isinstance(suggested, int) and _MIN_INTERVAL_MS <= suggested <= _MAX_INTERVAL_MS:
                    self._interval_ms = suggested
        except (httpx.HTTPError, ValueError, OSError, RuntimeError, TimeoutError):
            return

    async def _frame_loop(self) -> None:
        while not self._closed:
            await self._frame_ready.wait()
            self._frame_ready.clear()
            if self._closed:
                return
            payload = self._pending_frame
            self._pending_frame = None
            if payload is None:
                continue
            elapsed_ms = (time.monotonic() - self._last_frame_sent) * 1000
            wait_ms = self._interval_ms - elapsed_ms
            if wait_ms > 0:
                await asyncio.sleep(wait_ms / 1000)
                if self._pending_frame is not None:
                    payload = self._pending_frame
                    self._pending_frame = None
            self._last_frame_sent = time.monotonic()
            await self._post(payload)

    async def _event_loop(self) -> None:
        while not self._closed:
            payload = await self._events.get()
            await self._post(payload)
