"""Best-effort CDP screencast & step overlay publisher for ai_draft_replay runs."""

from __future__ import annotations

import asyncio
import time
from contextlib import suppress
from typing import Any

from playwright.async_api import BrowserContext, Page

_DEFAULT_INTERVAL_MS = 500
_MIN_INTERVAL_MS = 200
_MAX_INTERVAL_MS = 5000
_MAX_EVENT_QUEUE = 64
_CDP_OP_TIMEOUT_SECONDS = 2.0


class UiReplayLivePreview:
    """Streams throttled CDP JPEG frames and step overlays without blocking replay."""

    def __init__(
        self,
        client: Any,
        task_id: str,
        run_id: str,
        function_case_id: str = "",
    ) -> None:
        self._client = client
        self._task_id = task_id
        self._run_id = run_id
        self.function_case_id = function_case_id
        self._cdp: Any | None = None
        self._page: Page | None = None
        self._pending_frame: dict[str, Any] | None = None
        self._frame_ready = asyncio.Event()
        self._events: asyncio.Queue[dict[str, Any]] = asyncio.Queue(
            maxsize=_MAX_EVENT_QUEUE
        )
        self._frame_task: asyncio.Task[None] | None = None
        self._event_task: asyncio.Task[None] | None = None
        self._interval_ms = _DEFAULT_INTERVAL_MS
        self._last_frame_sent = 0.0
        self._secret_mask = False
        self._secret_page_url = ""
        self._closed = False

    def set_secret_mask(self, active: bool) -> None:
        self._secret_mask = active
        if active:
            self._pending_frame = None

    def latch_secret_page(self, url: str) -> None:
        self._secret_page_url = url
        self._pending_frame = None

    async def start(self, context: BrowserContext, page: Page) -> None:
        if self._client is None or not hasattr(self._client, "report_ui_live_preview"):
            return
        self._page = page
        self._frame_task = asyncio.create_task(self._frame_loop())
        self._event_task = asyncio.create_task(self._event_loop())
        try:
            cdp = await asyncio.wait_for(
                context.new_cdp_session(page), timeout=_CDP_OP_TIMEOUT_SECONDS
            )
            self._cdp = cdp
            cdp.on("Page.screencastFrame", self._on_screencast_frame)
            await asyncio.wait_for(
                cdp.send(
                    "Page.startScreencast",
                    {
                        "format": "jpeg",
                        "quality": 55,
                        "maxWidth": 1280,
                        "maxHeight": 720,
                        "everyNthFrame": 2,
                    },
                ),
                timeout=_CDP_OP_TIMEOUT_SECONDS,
            )
        except Exception:
            # CDP screencast is best-effort (e.g. unit-test mocks without new_cdp_session).
            self._cdp = None

    async def stop(self) -> None:
        self._closed = True
        self._frame_ready.set()
        if self._cdp is not None:
            with suppress(Exception):
                await asyncio.wait_for(
                    self._cdp.send("Page.stopScreencast"),
                    timeout=_CDP_OP_TIMEOUT_SECONDS,
                )
            with suppress(Exception):
                await asyncio.wait_for(
                    self._cdp.detach(), timeout=_CDP_OP_TIMEOUT_SECONDS
                )
            self._cdp = None
        for task in (self._frame_task, self._event_task):
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await task

    def _on_screencast_frame(self, payload: dict[str, Any]) -> None:
        if self._closed:
            return
        session_id = payload.get("sessionId")
        if self._cdp is not None and session_id is not None:
            asyncio.create_task(self._ack_frame(session_id))
        current_url = ""
        if self._page is not None:
            with suppress(Exception):
                current_url = str(self._page.url or "")
        if self._secret_page_url and current_url != self._secret_page_url:
            self._secret_page_url = ""
        if self._secret_mask or self._secret_page_url:
            return
        data = payload.get("data")
        if not isinstance(data, str) or not data:
            return
        metadata = payload.get("metadata") or {}
        vp = (
            self._page.viewport_size
            if self._page is not None and self._page.viewport_size
            else {"width": 1280, "height": 720}
        )
        dw = max(1, int(metadata.get("deviceWidth") or vp["width"] or 1280))
        dh = max(1, int(metadata.get("deviceHeight") or vp["height"] or 720))
        self._pending_frame = {
            "kind": "frame",
            "frame": {
                "mime": "image/jpeg",
                "data": data,
                "width": min(dw, 1280),
                "height": min(dh, 720),
                "deviceWidth": dw,
                "deviceHeight": dh,
                "currentUrl": current_url,
                "ts": time.time(),
            },
        }
        self._frame_ready.set()

    async def _ack_frame(self, session_id: Any) -> None:
        if self._cdp is None:
            return
        with suppress(Exception):
            await self._cdp.send("Page.screencastFrameAck", {"sessionId": session_id})

    def emit_step(
        self,
        *,
        step_order: int,
        step_name: str,
        keyword: str,
        locator_type: str | None,
        locator_value: str | None,
        display_value: str | None,
        status: str,
        duration_ms: int | None = None,
        error_message: str | None = None,
        box: dict[str, float] | None = None,
        viewport: dict[str, int] | None = None,
        masked: bool = False,
    ) -> None:
        if self._closed or self._client is None:
            return
        payload = {
            "kind": "step",
            "step": {
                "phase": "replaying",
                "functionCaseId": self.function_case_id,
                "stepOrder": step_order,
                "stepName": step_name[:256],
                "keyword": keyword[:64],
                "locatorType": locator_type,
                "locatorValue": locator_value[:512] if locator_value else None,
                "displayValue": "••••"
                if masked
                else (display_value[:256] if display_value else None),
                "status": status,
                "durationMs": duration_ms,
                "errorMessage": error_message[:1000] if error_message else None,
                "box": box,
                "viewport": viewport,
                "masked": masked,
                "ts": time.time(),
            },
        }
        if self._events.full():
            with suppress(asyncio.QueueEmpty):
                self._events.get_nowait()
        with suppress(asyncio.QueueFull):
            self._events.put_nowait(payload)

    async def _post(self, payload: dict[str, Any]) -> None:
        if self._client is None or not hasattr(self._client, "report_ui_live_preview"):
            return
        try:
            response = await asyncio.to_thread(
                self._client.report_ui_live_preview,
                self._task_id,
                self._run_id,
                payload,
            )
            if isinstance(response, dict):
                suggested = response.get("suggestedIntervalMs")
                if (
                    isinstance(suggested, int)
                    and _MIN_INTERVAL_MS <= suggested <= _MAX_INTERVAL_MS
                ):
                    self._interval_ms = suggested
        except Exception:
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
