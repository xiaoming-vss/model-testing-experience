"""Minimal HTTP client wrapper for platform protocol calls.

调用链路：
- `task_source/result_sink -> PlatformHttpClient`
- `post/get/patch` 分别服务于 claim、snapshot、started/progress/completed 等调用
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx

from testing_agent_ai_worker.core.children import children

# The control plane answers with one of these only when this worker no longer holds the
# execution: the lease expired or was taken over, the attempt is gone, or the worker token
# is no longer accepted. A 400 or 422 means the request itself is wrong.
LEASE_LOST_STATUSES = frozenset({401, 403, 404, 409, 410})
RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})
_request_loop: asyncio.AbstractEventLoop | None = None
_request_loop_pid = 0
_request_loop_lock = threading.Lock()


def _http_loop() -> asyncio.AbstractEventLoop:
    """Run cancellable network I/O even when a synchronous caller is on an agent event loop."""
    global _request_loop, _request_loop_pid
    with _request_loop_lock:
        if _request_loop is None or _request_loop_pid != os.getpid():
            loop = asyncio.new_event_loop()
            threading.Thread(target=loop.run_forever, name="platform-http", daemon=True).start()
            _request_loop = loop
            _request_loop_pid = os.getpid()
        return _request_loop


def lease_rejected(error: BaseException) -> bool:
    """Tell whether a platform call failed because the execution is no longer this worker's."""
    return (
        isinstance(error, httpx.HTTPStatusError)
        and error.response.status_code in LEASE_LOST_STATUSES
    )


def retryable(error: httpx.HTTPError) -> bool:
    return isinstance(error, httpx.TransportError) or (
        isinstance(error, httpx.HTTPStatusError)
        and error.response.status_code in RETRYABLE_STATUSES
    )


def await_http[T](
    operation: Callable[[], Awaitable[T]],
    deadline: float,
    stopped: Callable[[], bool] | None = None,
) -> T:
    async def run() -> T:
        return await operation()

    future = asyncio.run_coroutine_threadsafe(run(), _http_loop())
    try:
        while stopped is not None and not future.done() and not stopped():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                return future.result(timeout=min(remaining, 0.05))
            except TimeoutError:
                continue
        if stopped is not None and stopped() and not future.done():
            raise httpx.TimeoutException("Stopped waiting for in-flight platform request")
        return future.result(timeout=max(0.0, deadline - time.monotonic()))
    except TimeoutError:
        future.cancel()
        raise httpx.TimeoutException("Platform request deadline exceeded") from None
    except BaseException:
        future.cancel()
        raise


class RequestStartExpired(httpx.TimeoutException):
    """The original lease elapsed before the business request headers were sent."""


def _request_trace(
    cutoff: float, method: str, stopped: Callable[[], bool] | None = None
) -> Callable[..., Awaitable[None]]:
    """Use the locked HTTP/1.1 transport's pre-header trace, after TCP and TLS."""
    business_method = method.encode("ascii")

    async def check(event: str, info: dict[str, Any]) -> None:
        children.ensure_running()
        # An HTTPS proxy's CONNECT inherits the trace but belongs to connection setup.
        if (
            event == "http11.send_request_headers.started"
            and info["request"].method == business_method
            and (time.monotonic() >= cutoff or (stopped is not None and stopped()))
        ):
            raise RequestStartExpired("Platform request did not start within the lease")

    return check


async def _read_response(client: httpx.AsyncClient, request: httpx.Request) -> httpx.Response:
    response = await client.send(request, stream=True)
    try:
        if request.method != "GET" and response.status_code == 409:
            # The checkpoint conflict code is advisory. A slow error body must not
            # turn a known rejection into a retryable transport failure.
            try:
                async with asyncio.timeout(0.25):
                    await response.aread()
            except (TimeoutError, httpx.TransportError):
                pass
        response.raise_for_status()
        await response.aread()
        return response
    finally:
        await response.aclose()


@dataclass(slots=True)
class PlatformHttpClient:
    base_url: str
    worker_token: str = ""
    timeout_seconds: float = 60.0

    def _headers(self) -> dict[str, str]:
        """构造平台请求头。

        当前平台 worker 鉴权通过 `X-Worker-Token` 传递。
        """

        headers = {"Content-Type": "application/json"}
        if self.worker_token:
            headers["X-Worker-Token"] = self.worker_token
        return headers

    def _timeout(self, limit: float | None) -> float:
        """A caller's ``limit`` can only shorten the configured timeout."""
        if limit is None:
            return self.timeout_seconds
        return min(self.timeout_seconds, limit)

    def post(
        self,
        path: str,
        json_body: dict[str, Any],
        *,
        headers: dict[str, str] | None = None,
        timeout_seconds: float | None = None,
        deadline_monotonic: float | None = None,
        start_before_monotonic: float | None = None,
        stopped: Callable[[], bool] | None = None,
    ) -> dict[str, Any] | None:
        """发送 JSON POST 请求并返回解析后的 JSON。"""

        return self._write_json(
            "POST",
            path,
            json_body,
            timeout_seconds,
            deadline_monotonic,
            headers=headers,
            start_before_monotonic=start_before_monotonic,
            stopped=stopped,
        )

    def _write_json(
        self,
        method: str,
        path: str,
        body: dict[str, Any],
        limit: float | None,
        deadline_monotonic: float | None,
        *,
        headers: dict[str, str] | None = None,
        start_before_monotonic: float | None = None,
        stopped: Callable[[], bool] | None = None,
    ) -> dict[str, Any] | None:
        response = self.request(
            method,
            path,
            body=body,
            headers=headers,
            timeout_seconds=limit,
            deadline_monotonic=deadline_monotonic,
            start_before_monotonic=start_before_monotonic,
            stopped=stopped,
            abandon_on_stop=method == "PATCH" and stopped is not None,
        )
        return response.json() if response.content else None

    def request(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout_seconds: float | None = None,
        deadline_monotonic: float | None = None,
        start_before_monotonic: float | None = None,
        stopped: Callable[[], bool] | None = None,
        abandon_on_stop: bool = False,
    ) -> httpx.Response:
        self.validate_platform_url(path)
        now = time.monotonic()
        deadline = now + self._timeout(timeout_seconds)
        if deadline_monotonic is not None:
            deadline = min(deadline, deadline_monotonic)
        if deadline <= now:
            raise httpx.TimeoutException("Platform request deadline exceeded")

        async def send() -> httpx.Response:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            async with asyncio.timeout(remaining):
                async with httpx.AsyncClient(
                    base_url=self.base_url,
                    timeout=remaining,
                    headers={**self._headers(), **(headers or {})},
                    http2=False,
                    follow_redirects=False,
                ) as client:
                    children.ensure_running()
                    if (
                        start_before_monotonic is None
                        and deadline_monotonic is None
                        and stopped is None
                    ):
                        response = await client.request(method, path, json=body)
                    else:
                        cutoff = (
                            min(deadline, start_before_monotonic)
                            if start_before_monotonic is not None
                            else deadline
                        )
                        request = client.build_request(method, path, json=body)
                        if time.monotonic() >= cutoff or (stopped is not None and stopped()):
                            raise RequestStartExpired(
                                "Platform request did not start within the lease"
                            )
                        request.extensions["trace"] = _request_trace(cutoff, method, stopped)
                        if abandon_on_stop:
                            return await _read_response(client, request)
                        response = await client.send(request)
                    response.raise_for_status()
                    return response

        return await_http(send, deadline, stopped if abandon_on_stop else None)

    def get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        timeout_seconds: float | None = None,
        deadline_monotonic: float | None = None,
        headers: dict[str, str] | None = None,
        stopped: Callable[[], bool] | None = None,
    ) -> dict[str, Any] | None:
        """发送 GET 请求并返回解析后的 JSON。"""

        self.validate_platform_url(path)
        if deadline_monotonic is not None:
            if params:
                path = str(httpx.URL(path).copy_merge_params(params))
            response = self.request(
                "GET",
                path,
                timeout_seconds=timeout_seconds,
                deadline_monotonic=deadline_monotonic,
                headers=headers,
                stopped=stopped,
                abandon_on_stop=True,
            )
            return response.json() if response.content else None
        with httpx.Client(
            base_url=self.base_url,
            timeout=self._timeout(timeout_seconds),
            headers=self._headers(),
            follow_redirects=False,
        ) as client:
            response = client.get(path, params=params, headers=headers)
            response.raise_for_status()
            if not response.content:
                return None
            return response.json()

    def validate_platform_url(self, path: str) -> httpx.URL:
        """Parse a platform request URL after checking the configured origin."""
        try:
            candidate, base = httpx.URL(path), httpx.URL(self.base_url)
            allowed = (
                base.scheme in {"http", "https"}
                and bool(base.host)
                and not base.userinfo
                and not candidate.userinfo
                and (
                    (not candidate.scheme and not candidate.host and not path.startswith("//"))
                    or (candidate.scheme, candidate.host, candidate.port)
                    == (base.scheme, base.host, base.port)
                )
            )
        except (httpx.InvalidURL, ValueError):
            allowed = False
        if not allowed:
            raise ValueError("Request URL must belong to the platform")
        return candidate

    def get_signed_file_bytes(self, path: str) -> bytes:
        """Negotiate a fresh file ticket; never forward platform credentials to S3."""
        self.validate_platform_url(path)
        for attempt in range(3):
            try:
                with httpx.Client(
                    base_url=self.base_url,
                    timeout=self.timeout_seconds,
                    headers=self._headers(),
                    follow_redirects=False,
                ) as client:
                    response = client.get(path, headers={"Accept": "application/json"})
                    if response.is_error:
                        message = ""
                        try:
                            payload = response.json()
                            if isinstance(payload, dict) and isinstance(
                                payload.get("message"), str
                            ):
                                message = payload["message"].strip()[:1000]
                        except ValueError:
                            pass
                        detail = f"获取文件下载授权失败（HTTP {response.status_code}）"
                        if message:
                            detail += f"：{message}"
                        raise httpx.HTTPStatusError(
                            detail, request=response.request, response=response
                        )
                    if "application/json" not in response.headers.get("content-type", ""):
                        raise ValueError("Expected S3 download ticket from platform")
                    ticket = response.json()
                url = ticket["url"]
                if httpx.URL(url).scheme not in {"http", "https"}:
                    raise ValueError("Invalid object storage URL")
                with httpx.Client(timeout=self.timeout_seconds, follow_redirects=False) as storage:
                    with storage.stream("GET", url) as result:
                        if result.status_code in {403, 408, 429, 500, 502, 503, 504}:
                            if attempt < 2:
                                time.sleep(attempt + 1)
                                continue
                        if result.status_code != 200:
                            raise ValueError(f"Object download failed ({result.status_code})")
                        chunks, count, digest = [], 0, hashlib.sha256()
                        for chunk in result.iter_bytes():
                            count += len(chunk)
                            if count > ticket["size"]:
                                raise ValueError("Object size mismatch")
                            digest.update(chunk)
                            chunks.append(chunk)
                if count != ticket["size"] or digest.hexdigest() != ticket["sha256"]:
                    raise ValueError("Object checksum mismatch")
                return b"".join(chunks)
            except httpx.TransportError:
                if attempt == 2:
                    raise ValueError("File download transport failure") from None
                time.sleep(attempt + 1)
        raise ValueError("File download retry limit exceeded")

    def patch(
        self,
        path: str,
        json_body: dict[str, Any],
        *,
        timeout_seconds: float | None = None,
        deadline_monotonic: float | None = None,
        stopped: Callable[[], bool] | None = None,
    ) -> dict[str, Any] | None:
        """发送 JSON PATCH 请求并返回解析后的 JSON。"""

        return self._write_json(
            "PATCH", path, json_body, timeout_seconds, deadline_monotonic, stopped=stopped
        )
