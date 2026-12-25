"""控制面客户端：领取任务、读取快照、上报进度与结果。"""

from __future__ import annotations

import asyncio
import re
import time
from asyncio import sleep
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from types import NotImplementedType
from typing import Any
from urllib.parse import urlencode

import httpx

from ..contracts.parsing import parse_snapshot_response
from ..contracts.types import (
    UiCaseRunResult,
    UiSuiteItemRunResult,
    UiSuiteItemStartedPayload,
    UiSuiteRunResult,
    UiTaskHeartbeatPayload,
    UiTaskStartedPayload,
    UiWorkerTaskSnapshotResponse,
    WorkerConfig,
)
from ..core.reporting import ExecutionLeaseLost as ExecutionLeaseLost, current_attempt
from .artifacts import ArtifactUploader

CONTROL_PLANE_ROUTE_LIMIT = 200
_LEASE_PROOF_CAPABILITY = "lease-proof-v1"
_RETRYABLE_READ_STATUSES = frozenset({429, 500, 502, 503, 504})
_RETRY_DELAY_SECONDS = 0.2
_SAFE_ERROR_CODE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_SAFE_STATUS_DETAILS = {
    0: "no response",
    400: "bad request",
    401: "unauthorized",
    403: "forbidden",
    404: "not found",
    405: "method not allowed",
    409: "conflict",
    410: "gone",
    422: "validation failed",
    429: "rate limited",
}


def _safe_route(pathname: str) -> str:
    route = pathname.split("?", 1)[0].strip()
    if not route:
        return "/"
    return route[:CONTROL_PLANE_ROUTE_LIMIT]


def _status_detail(status_code: int) -> str:
    if status_code in _SAFE_STATUS_DETAILS:
        return _SAFE_STATUS_DETAILS[status_code]
    return "server error" if status_code >= 500 else "request rejected"


def _safe_error_code(response: httpx.Response) -> str:
    """Extract only a token-shaped error code; never retain the response body."""
    try:
        payload = response.json()
    except ValueError:
        return ""
    if not isinstance(payload, dict):
        return ""
    code = payload.get("code")
    if isinstance(code, bool):
        return ""
    if isinstance(code, int):
        code = str(code)
    if not isinstance(code, str):
        return ""
    code = code.strip()
    return code if _SAFE_ERROR_CODE.fullmatch(code) else ""


class ControlPlaneRequestError(Exception):
    """Control-plane HTTP failure with a fixed, body-free message."""

    def __init__(
        self,
        method: str,
        pathname: str,
        status_code: int,
        error_code: str = "",
    ) -> None:
        self.method = method.upper()
        self.pathname = _safe_route(pathname)
        self.status_code = status_code
        self.error_code = error_code if _SAFE_ERROR_CODE.fullmatch(error_code) else ""
        message = (
            f"control plane request failed: {self.method} {self.pathname} -> "
            f"{status_code} {_status_detail(status_code)}"
        )
        if self.error_code:
            message += f" (code={self.error_code})"
        super().__init__(message)


# The control plane answers with one of these only when this worker no longer holds
# the execution: the lease expired or was taken over, the task or run is gone, or the
# worker token is no longer accepted. A 400 or 422 means the request itself is wrong.
LEASE_LOST_STATUSES = frozenset({401, 403, 404, 409, 410})


def lease_rejection_status(error: Exception) -> int | None:
    """The status of the control plane's rejection of this execution, if that is ``error``."""
    if (
        isinstance(error, ControlPlaneRequestError)
        and error.status_code in LEASE_LOST_STATUSES
    ):
        return error.status_code
    return None


def raise_if_lease_lost(error: Exception) -> None:
    """Report the control plane's rejection of this execution as ``ExecutionLeaseLost``."""
    status = lease_rejection_status(error)
    if status is not None:
        raise ExecutionLeaseLost(status) from None


@dataclass(frozen=True)
class ClaimedTask:
    payload: dict[str, Any]
    snapshot_headers: dict[str, str] = field(repr=False)


def _identity_value(value: Any, limit: int) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= limit
        and value == value.strip()
        and "," not in value
        and value.isascii()
        and value.isprintable()
    )


def _check_snapshot_identity(
    data: dict[str, Any], task_id: str, run_id: str | None
) -> None:
    # Only parent identities belong to the lease. Collection items have their own run IDs.
    for record in (
        data,
        data.get("caseRun"),
        data.get("suiteRun"),
        data.get("collectionRun"),
    ):
        if not isinstance(record, dict):
            continue
        if record.get("taskId", task_id) != task_id:
            raise ValueError("快照 taskId 与领取任务不一致")
        if run_id and (
            record.get("runId", run_id) != run_id
            or record.get("suiteRunId", run_id) != run_id
        ):
            raise ValueError("快照运行 ID 与领取任务不一致")


class ControlPlaneClient:
    """控制面客户端类"""

    def __init__(self, config: WorkerConfig) -> None:
        """
        初始化控制面客户端

        Args:
            config: 工作配置
        """
        self._config = config
        self._task_read_headers: dict[str, dict[str, str]] = {}
        self._client = httpx.Client(
            base_url=config.control_plane_base_url.rstrip("/"),
            headers={
                "Content-Type": "application/json",
                "X-Worker-Token": config.worker_token,
            },
            timeout=config.request_timeout_ms / 1000,
        )

    def claim_next_task(self) -> ClaimedTask | None | NotImplementedType:
        """Claim the globally oldest task; ``NotImplemented`` means an older server."""
        pathname = "/internal/api-worker/tasks/claim-next"
        try:
            return self._claim(pathname, "api_dependency_graph/1.0")
        except ControlPlaneRequestError as error:
            if error.status_code == 404:
                return NotImplemented
            raise

    def claim_task(self) -> ClaimedTask | None:
        return self._claim("/internal/ui-worker/tasks/claim")

    def claim_api_task(self) -> ClaimedTask | None:
        return self._claim(
            "/internal/api-worker/tasks/claim", "api_dependency_graph/1.0"
        )

    def _claim(self, pathname: str, *capabilities: str) -> ClaimedTask | None:
        worker_id = self._config.worker_id
        data = self._request(
            "POST",
            pathname,
            {
                "workerId": worker_id,
                "capabilities": [*capabilities, _LEASE_PROOF_CAPABILITY],
            },
        )
        if not data:
            return None

        # The current producer binds the proof to the submitted worker ID without echoing it.
        worker_id = data.get("workerId", worker_id)
        run_id = data.get("runId")
        has_proof = "leaseProof" in data
        proof = data.pop("leaseProof", None)
        valid_identity = _identity_value(worker_id, 120) and _identity_value(run_id, 64)
        if has_proof and not (
            valid_identity
            and _identity_value(data.get("taskId"), 64)
            and _identity_value(proof, 100)
        ):
            raise ValueError("invalid negotiated snapshot identity")

        headers = (
            {"X-Worker-Id": worker_id, "X-Run-Id": run_id} if valid_identity else {}
        )
        if has_proof:
            headers["X-Worker-Lease-Proof"] = proof
        return ClaimedTask(data, headers)

    def task_stop_requested(self, domain: str, task_id: str) -> bool:
        """Check persistent stop intent for the current worker lease."""
        query = urlencode({"worker_id": self._config.worker_id})
        result = self._request(
            "GET",
            f"/internal/{domain}-worker/tasks/{task_id}/control?{query}",
            timeout=3,
        )
        return bool(result and result.get("stopRequested"))

    def _snapshot_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._config.control_plane_base_url.rstrip("/"),
            headers={
                "Content-Type": "application/json",
                "X-Worker-Token": self._config.worker_token,
            },
        )

    async def _get_snapshot(
        self,
        domain: str,
        task_id: str,
        headers: dict[str, str],
        remaining_seconds: Callable[[], float],
        on_lease_lost: Callable[[], None] | None,
    ) -> dict[str, Any]:
        pathname = f"/internal/{domain}-worker/tasks/{task_id}/snapshot"
        if remaining_seconds() <= 0:
            raise ExecutionLeaseLost()
        async with self._snapshot_client() as client:
            retry_available = True
            while True:
                remaining = remaining_seconds()
                if remaining <= 0:
                    raise ExecutionLeaseLost()
                timeout = min(remaining, self._config.request_timeout_ms / 1000)
                data = None
                error = None
                retryable = False
                try:
                    # httpx read timeouts apply per chunk. Bound the whole response too.
                    async with asyncio.timeout(timeout):
                        async with client.stream(
                            "GET",
                            pathname,
                            headers=headers,
                            timeout=timeout,
                            follow_redirects=False,
                        ) as response:
                            status = response.status_code
                            if not response.is_success:
                                error = ControlPlaneRequestError(
                                    "GET", pathname, status
                                )
                                retryable = status in _RETRYABLE_READ_STATUSES
                                # Latch the refusal before closing the stream can suspend.
                                if (
                                    status in LEASE_LOST_STATUSES
                                    and on_lease_lost is not None
                                ):
                                    on_lease_lost()
                            elif status != 204 and await response.aread():
                                data = self._unwrap_response_data(response.json())
                except Exception as exc:
                    if error is None:
                        error = ControlPlaneRequestError("GET", pathname, 0)
                        retryable = isinstance(
                            exc, (httpx.TransportError, TimeoutError)
                        )
                if error is None:
                    if remaining_seconds() <= 0:
                        raise ExecutionLeaseLost()
                    if data is None:
                        raise ValueError(f"{domain} task {task_id} snapshot is empty")
                    _check_snapshot_identity(data, task_id, headers.get("X-Run-Id"))
                    return data

                if not retryable:
                    raise error
                remaining = remaining_seconds()
                if remaining <= 0:
                    raise ExecutionLeaseLost()
                if not retry_available or remaining <= _RETRY_DELAY_SECONDS:
                    raise error
                retry_available = False
                await sleep(_RETRY_DELAY_SECONDS)

    async def get_api_task_snapshot(
        self,
        task_id: str,
        headers: dict[str, str],
        remaining_seconds: Callable[[], float],
        on_lease_lost: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        return await self._get_snapshot(
            "api", task_id, headers, remaining_seconds, on_lease_lost
        )

    def download_api_case_file(
        self, task_id: str, file_id: str, max_bytes: int
    ) -> bytes:
        return self._download_test_file("api", task_id, file_id, max_bytes)

    def download_ui_file(self, task_id: str, file_id: str, max_bytes: int) -> bytes:
        return self._download_test_file("ui", task_id, file_id, max_bytes)

    def _download_test_file(
        self, domain: str, task_id: str, file_id: str, max_bytes: int
    ) -> bytes:
        """Stream one frozen multipart file and verify its size and SHA-256."""
        import hashlib

        pathname = f"/internal/{domain}-worker/tasks/{task_id}/files/{file_id}"
        params = {"workerId": self._config.worker_id}
        attempts = 2
        for attempt in range(attempts):
            try:
                with self._client.stream("GET", pathname, params=params) as response:
                    if (
                        response.status_code in {429, 500, 502, 503, 504}
                        and attempt + 1 < attempts
                    ):
                        response.read()
                        time.sleep(0.2)
                        continue
                    if response.status_code >= 400:
                        raise ControlPlaneRequestError(
                            "GET", pathname, response.status_code
                        )
                    digest = hashlib.sha256()
                    chunks: list[bytes] = []
                    count = 0
                    for chunk in response.iter_bytes():
                        count += len(chunk)
                        if count > max_bytes:
                            raise ValueError("测试文件超过下载大小限制")
                        digest.update(chunk)
                        chunks.append(chunk)
                    content = b"".join(chunks)
                    expected = response.headers.get("X-Content-SHA256", "")
                    if expected and digest.hexdigest() != expected:
                        raise ValueError("测试文件摘要校验失败")
                    return content
            except ControlPlaneRequestError:
                raise
            except httpx.HTTPError as exc:
                if attempt + 1 < attempts:
                    time.sleep(0.2)
                    continue
                raise ControlPlaneRequestError("GET", pathname, 0) from exc
        raise ControlPlaneRequestError("GET", pathname, 0)

    def report_api_task_started(self, task_id: str, started_at: str) -> None:
        """上报 API 任务开始。"""
        self._request(
            "POST",
            f"/internal/api-worker/tasks/{task_id}/started",
            {
                "workerId": self._config.worker_id,
                "startedAt": started_at,
            },
        )

    def report_api_task_heartbeat(self, task_id: str, heartbeat_at: str) -> None:
        """上报 API 任务心跳。"""
        self._request(
            "POST",
            f"/internal/api-worker/tasks/{task_id}/heartbeat",
            {
                "workerId": self._config.worker_id,
                "heartbeatAt": heartbeat_at,
            },
        )

    def report_api_collection_item_started(
        self, task_id: str, item_id: str, payload: dict[str, Any]
    ) -> None:
        """上报 API collection item 开始。"""
        body = {
            "workerId": self._config.worker_id,
            **payload,
        }
        self._request(
            "POST",
            f"/internal/api-worker/tasks/{task_id}/collection-items/{item_id}/started",
            body,
        )

    def report_api_collection_item_completed(
        self, task_id: str, item_id: str, payload: dict[str, Any]
    ) -> None:
        """上报 API collection item 完成。"""
        body = {
            "workerId": self._config.worker_id,
            **payload,
        }
        self._request(
            "POST",
            f"/internal/api-worker/tasks/{task_id}/collection-items/{item_id}/completed",
            body,
        )

    def report_api_task_completed(self, task_id: str, payload: dict[str, Any]) -> None:
        """上报 API 任务完成。"""
        body = {
            "workerId": self._config.worker_id,
            **payload,
        }
        self._request("POST", f"/internal/api-worker/tasks/{task_id}/completed", body)

    async def get_task_snapshot(
        self,
        task_id: str,
        headers: dict[str, str],
        remaining_seconds: Callable[[], float],
        on_lease_lost: Callable[[], None] | None = None,
    ) -> UiWorkerTaskSnapshotResponse:
        if headers:
            self._task_read_headers[task_id] = dict(headers)
        return parse_snapshot_response(
            await self._get_snapshot(
                "ui", task_id, headers, remaining_seconds, on_lease_lost
            ),
            default_task_id=task_id,
            default_screenshot_policy="on_failure",
        )

    def resolve_ui_run_variables(
        self, task_id: str, run_id: str, names: list[str]
    ) -> dict[str, Any]:
        """
        获取本次运行环境下指定变量的当前取值。

        Args:
            task_id: 当前任务 ID
            run_id: 用例运行或套件运行的业务标识
            names: 需要解析的变量名

        Returns:
            包含 values 与 missing 的响应
        """
        data = self._request(
            "POST",
            f"/internal/ui-runs/{run_id}/variables:resolve",
            {
                "taskId": task_id,
                "workerId": self._config.worker_id,
                "names": list(names),
            },
            timeout=5.0,
            retries=1,
        )
        return data or {}

    def write_ui_run_variables(
        self, task_id: str, run_id: str, items: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """
        把后置提取的结果立即写回运行环境。

        Args:
            task_id: 当前任务 ID
            run_id: 用例运行或套件运行的业务标识
            items: name / value / orderNo 列表

        Returns:
            包含 results 的响应
        """
        data = self._request(
            "POST",
            f"/internal/ui-runs/{run_id}/variables:write",
            {
                "taskId": task_id,
                "workerId": self._config.worker_id,
                "items": list(items),
            },
            timeout=5.0,
            retries=1,
        )
        return data or {}

    def report_task_started(self, task_id: str, payload: UiTaskStartedPayload) -> None:
        """
        上报任务开始

        Args:
            task_id: 任务 ID
            payload: 开始负载
        """
        self._request(
            "POST",
            f"/internal/ui-worker/tasks/{task_id}/started",
            self._serialize(payload),
        )

    def report_task_heartbeat(
        self, task_id: str, payload: UiTaskHeartbeatPayload
    ) -> None:
        """
        上报心跳

        Args:
            task_id: 任务 ID
            payload: 心跳负载
        """
        self._request(
            "POST",
            f"/internal/ui-worker/tasks/{task_id}/heartbeat",
            self._serialize(payload),
        )

    def report_ui_live_preview(
        self, task_id: str, run_id: str, payload: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Best-effort publish of CDP frame or step overlay for ai_draft_replay."""
        negotiated = self._task_read_headers.get(task_id)
        headers = (
            dict(negotiated)
            if negotiated
            else (
                {"X-Worker-Id": self._config.worker_id, "X-Run-Id": run_id}
                if run_id
                else {"X-Worker-Id": self._config.worker_id}
            )
        )
        return self._request(
            "POST",
            f"/internal/ui-worker/tasks/{task_id}/live-preview",
            payload,
            timeout=2.0,
            headers=headers,
        )

    def report_ui_steps(
        self, task_id: str, item_id: str | None, steps: list[dict[str, Any]]
    ) -> None:
        """Publish a snapshot of UI progress, with verified artifact references."""
        path = f"/internal/ui-worker/tasks/{task_id}"
        if item_id is not None:
            path += f"/suite-items/{item_id}"
        body = self._to_camel_case({"step_results": steps})
        body = ArtifactUploader(self._config, self._request).publish(task_id, body)
        self._request(
            "POST",
            path + "/steps",
            {"workerId": self._config.worker_id, **body},
            timeout=3,
        )

    def report_suite_item_started(
        self, task_id: str, item_id: str, payload: UiSuiteItemStartedPayload
    ) -> None:
        """
        上报测试集项开始

        Args:
            task_id: 任务 ID
            item_id: 测试集项 ID
            payload: 开始负载
        """
        body = {
            "workerId": self._config.worker_id,
            **self._serialize(payload),
        }
        self._request(
            "POST",
            f"/internal/ui-worker/tasks/{task_id}/suite-items/{item_id}/started",
            body,
        )

    def report_suite_item_completed(
        self, task_id: str, item_id: str, payload: UiSuiteItemRunResult
    ) -> None:
        """
        上报测试集项完成

        Args:
            task_id: 任务 ID
            item_id: 测试集项 ID
            payload: 完成负载
        """
        result = self._serialize(payload)
        body = {
            "workerId": self._config.worker_id,
            **ArtifactUploader(self._config, self._request).publish(task_id, result),
        }
        self._request(
            "POST",
            f"/internal/ui-worker/tasks/{task_id}/suite-items/{item_id}/completed",
            body,
        )

    def report_task_completed(
        self, task_id: str, payload: UiCaseRunResult | UiSuiteRunResult
    ) -> None:
        """
        上报任务完成

        Args:
            task_id: 任务 ID
            payload: 完成负载
        """
        result = self._serialize(payload)
        artifacts = ArtifactUploader(self._config, self._request)
        body = {
            "workerId": self._config.worker_id,
            **artifacts.publish(task_id, result),
        }
        self._request(
            "POST", f"/internal/ui-worker/tasks/{task_id}/completed", body, timeout=300
        )
        self._task_read_headers.pop(task_id, None)
        artifacts.cleanup(task_id)

    def _request(
        self,
        method: str,
        pathname: str,
        body: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
        retries: int = 0,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any] | None:
        """
        发送 HTTP 请求

        Args:
            method: HTTP 方法
            pathname: 请求路径
            body: 请求体
            timeout: 本次请求超时秒数，缺省使用客户端配置
            retries: 传输失败或 5xx 时的重试次数

        Returns:
            响应数据，如果状态码为 204 则返回 None

        Raises:
            ControlPlaneRequestError: 控制面返回错误状态或连接失败时抛出
        """
        attempt = 0
        while True:
            kwargs: dict[str, Any] = {}
            scope = current_attempt.get()
            if scope is not None and method == "POST" and "/tasks/" in pathname:
                task_id = pathname.split("/tasks/", 1)[1].split("/", 1)[0]
                scope.check(task_id)
            if headers:
                kwargs["headers"] = headers
            if body is not None:
                kwargs["json"] = body
            if timeout is not None:
                kwargs["timeout"] = timeout
            try:
                response = self._client.request(method, pathname, **kwargs)

                if response.status_code == 204:
                    return None

                response.raise_for_status()

                if not response.content:
                    return None

                return self._unwrap_response_data(response.json())
            except httpx.HTTPStatusError as e:
                status = e.response.status_code
                code = _safe_error_code(e.response)
                error = ControlPlaneRequestError(method, pathname, status, code)
                retryable = status >= 500
            except Exception:
                # No status exists, and the exception text may quote a URL or request line.
                error = ControlPlaneRequestError(method, pathname, 0)
                retryable = True
            if not retryable or attempt >= retries:
                raise error
            attempt += 1
            time.sleep(_RETRY_DELAY_SECONDS)

    def _unwrap_response_data(self, payload: Any) -> dict[str, Any] | None:
        """兼容后端标准响应包裹和 worker 裸响应。"""
        if not isinstance(payload, dict):
            return None
        if "code" in payload and "data" in payload:
            data = payload.get("data")
            return data if isinstance(data, dict) else None
        return payload

    def _serialize(self, payload: Any) -> dict[str, Any]:
        """把负载数据类序列化为驼峰键的字典"""
        return self._to_camel_case(asdict(payload))

    def _to_camel_case(self, data: dict[str, Any]) -> dict[str, Any]:
        """将下划线命名转换为驼峰命名"""
        result: dict[str, Any] = {}
        for key, value in data.items():
            # 转换 key
            parts = key.split("_")
            camel_key = parts[0] + "".join(p.capitalize() for p in parts[1:])

            # 递归转换嵌套的字典
            if isinstance(value, dict):
                result[camel_key] = self._to_camel_case(value)
            # 递归转换列表中的字典
            elif isinstance(value, list):
                result[camel_key] = [
                    self._to_camel_case(item) if isinstance(item, dict) else item
                    for item in value
                ]
            else:
                result[camel_key] = value

        return result
