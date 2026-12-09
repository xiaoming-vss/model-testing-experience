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
from urllib.parse import urlparse

import httpx

# The control plane answers with one of these only when this worker no longer holds the
# execution: the lease expired or was taken over, the attempt is gone, or the worker token
# is no longer accepted. A 400 or 422 means the request itself is wrong.
LEASE_LOST_STATUSES = frozenset({401, 403, 404, 409, 410})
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


class RequestStartExpired(httpx.TimeoutException):
    """The original lease elapsed before the business request headers were sent."""


def _completion_trace(cutoff: float, method: str) -> Callable[..., Awaitable[None]]:
    """Use the locked HTTP/1.1 transport's pre-header trace, after TCP and TLS."""
    business_method = method.encode("ascii")

    async def check(event: str, info: dict[str, Any]) -> None:
        # An HTTPS proxy's CONNECT inherits the trace but belongs to connection setup.
        if (
            event == "http11.send_request_headers.started"
            and info["request"].method == business_method
            and time.monotonic() >= cutoff
        ):
            raise RequestStartExpired("Platform request did not start within the lease")

    return check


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
        timeout_seconds: float | None = None,
        deadline_monotonic: float | None = None,
        start_before_monotonic: float | None = None,
    ) -> dict[str, Any] | None:
        """发送 JSON POST 请求并返回解析后的 JSON。"""

        return self._write_json(
            "POST",
            path,
            json_body,
            timeout_seconds,
            deadline_monotonic,
            start_before_monotonic=start_before_monotonic,
        )

    def _write_json(
        self,
        method: str,
        path: str,
        body: dict[str, Any],
        limit: float | None,
        deadline_monotonic: float | None,
        *,
        start_before_monotonic: float | None = None,
    ) -> dict[str, Any] | None:
        now = time.monotonic()
        deadline = now + self._timeout(limit)
        if deadline_monotonic is not None:
            deadline = min(deadline, deadline_monotonic)
        if deadline <= now:
            raise httpx.TimeoutException("Platform request deadline exceeded")

        async def send() -> dict[str, Any] | None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            async with asyncio.timeout(remaining):
                async with httpx.AsyncClient(
                    base_url=self.base_url, timeout=remaining, headers=self._headers(), http2=False
                ) as client:
                    if start_before_monotonic is None:
                        response = await client.request(method, path, json=body)
                    else:
                        request = client.build_request(method, path, json=body)
                        if time.monotonic() >= start_before_monotonic:
                            raise RequestStartExpired(
                                "Platform request did not start within the lease"
                            )
                        request.extensions["trace"] = _completion_trace(
                            start_before_monotonic, method
                        )
                        response = await client.send(request)
                    response.raise_for_status()
                    return response.json() if response.content else None

        loop = _http_loop()
        future = asyncio.run_coroutine_threadsafe(send(), loop)
        try:
            return future.result(timeout=max(0.0, deadline - time.monotonic()))
        except TimeoutError:
            future.cancel()
            raise httpx.TimeoutException("Platform request deadline exceeded") from None
        except BaseException:
            future.cancel()
            raise

    def get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any] | None:
        """发送 GET 请求并返回解析后的 JSON。"""

        with httpx.Client(
            base_url=self.base_url,
            timeout=self._timeout(timeout_seconds),
            headers=self._headers(),
        ) as client:
            response = client.get(path, params=params)
            response.raise_for_status()
            if not response.content:
                return None
            return response.json()

    def _validate_file_url(self, path: str) -> None:
        parsed, base = urlparse(path), urlparse(self.base_url)
        if parsed.netloc and (parsed.scheme, parsed.netloc) != (base.scheme, base.netloc):
            raise ValueError("File authorization URL must belong to the platform")

    def get_signed_file_bytes(self, path: str) -> bytes:
        """Negotiate a fresh file ticket; never forward platform credentials to S3."""
        self._validate_file_url(path)
        for attempt in range(3):
            try:
                with httpx.Client(
                    base_url=self.base_url, timeout=self.timeout_seconds, headers=self._headers()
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
                if urlparse(url).scheme not in {"http", "https"}:
                    raise ValueError("Invalid object storage URL")
                with httpx.Client(timeout=self.timeout_seconds) as storage:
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
    ) -> dict[str, Any] | None:
        """发送 JSON PATCH 请求并返回解析后的 JSON。"""

        return self._write_json("PATCH", path, json_body, timeout_seconds, deadline_monotonic)

    def get_with_retry(
        self,
        path: str,
        max_retries: int = 3,
        backoff_base: float = 1.0,
    ) -> dict[str, Any] | None:
        """为易抖动的只读接口提供简单重试。

        当前主要用于获取 LLM 凭证，避免短时网络问题直接打断任务执行。
        """

        last_error: Exception | None = None
        for attempt in range(max_retries):
            try:
                return self.get(path)
            except Exception as exc:  # pragma: no cover - runtime/network branch
                last_error = exc
                if attempt == max_retries - 1:
                    break
                time.sleep(backoff_base * (attempt + 1))
        if last_error is not None:
            raise last_error
        return None
