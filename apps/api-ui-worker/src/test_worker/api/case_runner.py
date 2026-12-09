"""API case runner."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
import traceback
from datetime import datetime, timezone
from typing import Any

from ..control_plane.client import ControlPlaneRequestError, raise_if_lease_lost
from .http_client import execute_request
from .multipart import encode_multipart
from .rule_runtime import run_assert_rules, run_extract_rules
from .scenario_runtime import ScenarioInputError, build_scenario_request
from .template_runtime import (
    dump_runtime_vars,
    load_runtime_vars,
    render_json_body,
    render_json_map,
    render_template,
)

MAX_CASE_FILE_BYTES = 50 * 1024 * 1024
MAX_CASE_FILES_TOTAL_BYTES = 100 * 1024 * 1024
# One collection run keeps a file cache; cap it so repeated large cases cannot grow memory without bound.
MAX_FILE_CACHE_BYTES = 200 * 1024 * 1024
LOGGER = logging.getLogger(__name__)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ApiCaseRunner:
    """Runs a single API case snapshot and returns a worker completion payload."""

    def __init__(self, control_plane_client: Any | None = None) -> None:
        self._control_plane_client = control_plane_client

    async def run(
        self,
        snapshot: dict[str, Any],
        runtime_vars: dict[str, str] | None = None,
        file_cache: dict[str, bytes] | None = None,
    ) -> dict[str, Any]:
        started_at = now_iso()
        started_monotonic = time.monotonic()
        vars_map = load_runtime_vars(snapshot.get("runtimeVarsJson"))
        if runtime_vars:
            vars_map.update(runtime_vars)

        request_snapshot: dict[str, Any]
        response_snapshot: dict[str, Any] = {
            "statusCode": 0,
            "headersJson": "{}",
            "body": "",
        }
        extract_results: list[dict[str, Any]] = []
        assert_results: list[dict[str, Any]] = []
        error_message = ""
        template = snapshot.get("requestTemplate")
        scenario_step = (
            template.get("scenarioStepId") if isinstance(template, dict) else None
        )

        try:
            request_snapshot, request = build_request(snapshot, vars_map)
            if request.get("multipart"):
                await self._attach_files(
                    snapshot.get("taskId", ""),
                    request,
                    file_cache if file_cache is not None else {},
                )
            response_snapshot = await execute_request(
                request, request.get("timeoutMs", 30000)
            )
            extract_results = run_extract_rules(
                snapshot.get("extractRules", []), response_snapshot, vars_map
            )
            assert_results = run_assert_rules(
                snapshot.get("assertRules", []), response_snapshot, vars_map
            )
            status = (
                "failed"
                if _has_rule_failure(extract_results, assert_results)
                else "success"
            )
            success = status == "success"
            if status == "failed" and scenario_step:
                failed = next(
                    result
                    for result in [*extract_results, *assert_results]
                    if not result["success"]
                )
                field = (
                    failed.get("targetExpr")
                    or failed.get("sourceExpr")
                    or failed.get("varKey")
                    or failed.get("assertSource")
                )
                error_message = f"步骤 {scenario_step} 的检查 {field} 未通过"
        except Exception as exc:
            # 租约被回收后不能把控制面拒绝记成用例失败，否则整个运行会继续跑下去。
            raise_if_lease_lost(exc)
            request_snapshot = snapshot.get("request", {}) or {}
            status = "error"
            success = False
            if scenario_step and not isinstance(exc, ScenarioInputError):
                LOGGER.error(
                    "api_scenario_request_failed task_id=%s step_id=%s error_type=%s\n%s",
                    snapshot.get("taskId"),
                    scenario_step,
                    type(exc).__name__,
                    "".join(traceback.format_tb(exc.__traceback__)),
                )
                error_message = (
                    f"步骤 {scenario_step} 请求执行异常（{type(exc).__name__}）"
                )
            else:
                error_message = str(exc)

        finished_at = now_iso()
        duration_ms = int((time.monotonic() - started_monotonic) * 1000)
        return {
            "taskId": snapshot.get("taskId", ""),
            "runId": snapshot.get("runId", ""),
            "collectionRunId": snapshot.get("collectionRunId", ""),
            "collectionId": snapshot.get("collectionId", ""),
            "caseId": snapshot.get("caseId", ""),
            "status": status,
            "success": success,
            "startedAt": started_at,
            "finishedAt": finished_at,
            "durationMs": duration_ms,
            "errorMessage": error_message,
            "request": request_snapshot,
            "response": response_snapshot,
            "runtimeVarsJson": dump_runtime_vars(vars_map),
            "extractResults": extract_results,
            "assertResults": assert_results,
        }

    async def _attach_files(
        self,
        task_id: str,
        request: dict[str, Any],
        cache: dict[str, bytes],
    ) -> None:
        metadata = request.pop("files", []) or []
        data = request.pop("data", {}) or {}
        parts: list[tuple[str, str, str, bytes]] = []
        total = 0
        for item in metadata:
            field = str(item.get("field") or "").strip()
            file_id = str(item.get("fileId") or "").strip()
            if not field:
                raise ValueError("multipart 文件部件缺少字段名")
            if not file_id:
                raise ValueError(f"文件部件 {field} 尚未绑定测试文件")
            content = cache.get(file_id)
            if content is None:
                if self._control_plane_client is None:
                    raise ValueError("离线模式无法下载测试文件")
                try:
                    downloaded: bytes = await asyncio.to_thread(
                        self._control_plane_client.download_api_case_file,
                        task_id,
                        file_id,
                        MAX_CASE_FILE_BYTES,
                    )
                except ControlPlaneRequestError as error:
                    # 404 表示文件不可用（已解绑或元数据不匹配），按用例级失败处理；
                    # 401/403/409/410 才说明本任务已不持有执行权。
                    if error.status_code == 404:
                        raise ValueError(
                            f"文件部件 {field} 的测试文件不可用"
                        ) from error
                    raise
                cache[file_id] = downloaded
                if sum(len(value) for value in cache.values()) > MAX_FILE_CACHE_BYTES:
                    cache.clear()
                content = downloaded
            expected_size = int(item.get("size") or 0)
            expected_sha = str(item.get("sha256") or "")
            if expected_size and len(content) != expected_size:
                raise ValueError(f"文件部件 {field} 大小校验失败")
            if expected_sha and hashlib.sha256(content).hexdigest() != expected_sha:
                raise ValueError(f"文件部件 {field} 摘要校验失败")
            total += len(content)
            if total > MAX_CASE_FILES_TOTAL_BYTES:
                raise ValueError("multipart 文件总大小超过限制")
            filename = str(item.get("filename") or file_id)
            content_type = str(item.get("contentType") or "application/octet-stream")
            parts.append((field, filename, content_type, content))
        body, content_type = encode_multipart(data, parts)
        headers = {
            key: value
            for key, value in (request.get("headers") or {}).items()
            if str(key).strip().lower() != "content-type"
        }
        headers["Content-Type"] = content_type
        request["headers"] = headers
        request["content"] = body
        request.pop("multipart", None)


def build_request(
    snapshot_request: dict[str, Any], runtime_vars: dict[str, str]
) -> tuple[dict[str, Any], dict[str, Any]]:
    request_template = snapshot_request.get("requestTemplate")
    if isinstance(request_template, dict):
        if "scenarioStepId" in request_template:
            return build_scenario_request(request_template, runtime_vars)
        return build_request_from_template(request_template, runtime_vars)

    return build_request_from_rendered_snapshot(
        snapshot_request.get("request", snapshot_request), runtime_vars
    )


def build_request_from_template(
    template: dict[str, Any], runtime_vars: dict[str, str]
) -> tuple[dict[str, Any], dict[str, Any]]:
    # One cache per request: the same built-in function (for example a uuid in the
    # path and in the body) resolves to one value.
    builtins: dict[str, str] = {}
    method = (template.get("method") or "GET").upper()
    base_url = render_template(template.get("baseUrl", ""), runtime_vars, builtins)
    url_template = render_template(
        template.get("urlTemplate", ""), runtime_vars, builtins
    )
    url = join_base_url(base_url, url_template)
    headers = render_json_map(template.get("headersJson", "{}"), runtime_vars, builtins)
    query = render_json_map(template.get("queryJson", "{}"), runtime_vars, builtins)
    body_type = template.get("bodyType") or "none"
    body = ""
    files = normalize_files(template.get("files"))
    if body_type == "multipart":
        headers = without_content_type(headers)
    request: dict[str, Any] = {
        "method": method,
        "url": url,
        "headers": headers,
        "query": query,
        "timeoutMs": template.get("timeoutMs", 30000),
    }

    if body_type == "json" and template.get("bodyJson"):
        json_body, rendered_body = render_json_body(
            template.get("bodyJson"), runtime_vars, builtins
        )
        request["json"] = json_body
        body = rendered_body
    elif body_type in {"form", "multipart"} and template.get("bodyJson"):
        form_body = render_json_map(template.get("bodyJson"), runtime_vars, builtins)
        request["data"] = form_body
        body = json.dumps(form_body, ensure_ascii=False, separators=(",", ":"))
    elif body_type == "raw" and template.get("bodyText"):
        body = render_template(template.get("bodyText"), runtime_vars, builtins)
        request["content"] = body
    if body_type == "multipart":
        request["multipart"] = True
        request["files"] = files

    request_snapshot = {
        "method": method,
        "url": url,
        "headersJson": json.dumps(headers, ensure_ascii=False, separators=(",", ":")),
        "queryJson": json.dumps(query, ensure_ascii=False, separators=(",", ":")),
        "bodyType": body_type,
        "body": body,
    }
    if body_type == "multipart":
        request_snapshot["files"] = files
    return request_snapshot, request


def build_request_from_rendered_snapshot(
    snapshot_request: dict[str, Any], runtime_vars: dict[str, str]
) -> tuple[dict[str, Any], dict[str, Any]]:
    builtins: dict[str, str] = {}
    method = (snapshot_request.get("method") or "GET").upper()
    url = render_template(snapshot_request.get("url", ""), runtime_vars, builtins)
    headers = render_json_map(
        snapshot_request.get("headersJson", "{}"), runtime_vars, builtins
    )
    query = render_json_map(
        snapshot_request.get("queryJson", "{}"), runtime_vars, builtins
    )
    body_type = snapshot_request.get("bodyType") or "none"
    body = render_template(snapshot_request.get("body", ""), runtime_vars, builtins)
    files = normalize_files(snapshot_request.get("files"))
    if body_type == "multipart":
        headers = without_content_type(headers)
    request: dict[str, Any] = {
        "method": method,
        "url": url,
        "headers": headers,
        "query": query,
        "timeoutMs": snapshot_request.get("timeoutMs", 30000),
    }

    if body_type == "json" and body:
        json_body, rendered_body = render_json_body(body, runtime_vars, builtins)
        request["json"] = json_body
        body = rendered_body
    elif body_type in {"form", "multipart"} and body:
        form_body = render_json_map(body, runtime_vars, builtins)
        request["data"] = form_body
        body = json.dumps(form_body, ensure_ascii=False, separators=(",", ":"))
    elif body_type == "raw" and body:
        request["content"] = body
    if body_type == "multipart":
        request["multipart"] = True
        request["files"] = files

    request_snapshot = {
        "method": method,
        "url": url,
        "headersJson": json.dumps(headers, ensure_ascii=False, separators=(",", ":")),
        "queryJson": json.dumps(query, ensure_ascii=False, separators=(",", ":")),
        "bodyType": body_type,
        "body": body,
    }
    if body_type == "multipart":
        request_snapshot["files"] = files
    return request_snapshot, request


def normalize_files(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    return [
        {
            "field": str(item.get("field") or ""),
            "fileId": str(item.get("fileId") or item.get("file_id") or ""),
            "filename": str(item.get("filename") or ""),
            "contentType": str(
                item.get("contentType") or item.get("content_type") or ""
            ),
            "size": int(item.get("size") or 0),
            "sha256": str(item.get("sha256") or ""),
            **(
                {"testDataVersion": item["testDataVersion"]}
                if item.get("testDataVersion")
                else {}
            ),
        }
        for item in raw
        if isinstance(item, dict)
    ]


def without_content_type(headers: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in headers.items()
        if str(key).strip().lower() != "content-type"
    }


def join_base_url(base_url: str, path: str) -> str:
    if path.startswith(("http://", "https://")):
        return path
    if not base_url.strip():
        return path
    if not path.strip():
        return base_url.rstrip("/")
    return f"{base_url.rstrip('/')}/{path.lstrip('/')}"


def _has_rule_failure(
    extract_results: list[dict[str, Any]], assert_results: list[dict[str, Any]]
) -> bool:
    return any(
        not result.get("success", False) for result in extract_results + assert_results
    )
