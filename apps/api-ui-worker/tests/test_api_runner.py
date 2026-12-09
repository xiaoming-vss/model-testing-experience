from __future__ import annotations

import asyncio
import hashlib
import json

import pytest

from test_worker.api.case_runner import ApiCaseRunner
from test_worker.api.collection_runner import ApiCollectionRunner
from test_worker.control_plane.client import (
    ControlPlaneRequestError,
    ExecutionLeaseLost,
)


def test_api_case_runner_extracts_and_asserts(monkeypatch):
    captured_requests = []

    async def fake_execute(request, timeout_ms):
        captured_requests.append(request)
        return {
            "statusCode": 200,
            "headersJson": '{"X-Trace":"trace-1"}',
            "body": '{"data":{"token":"token-1","name":"acme","count":2}}',
        }

    monkeypatch.setattr("test_worker.api.case_runner.execute_request", fake_execute)

    snapshot = {
        "taskId": "task-1",
        "runId": "run-1",
        "caseId": "case-1",
        "collectionId": "collection-1",
        "environmentId": "env-1",
        "runtimeVarsJson": '{"tenant":"acme"}',
        "request": {
            "method": "GET",
            "url": "http://example.test/{{tenant}}",
            "headersJson": '{"X-Tenant":"{{tenant}}"}',
            "queryJson": "{}",
            "bodyType": "none",
            "body": "",
        },
        "extractRules": [
            {
                "extractRuleId": "extract-1",
                "name": "token",
                "enabled": True,
                "orderNo": 1,
                "source": "body_jsonpath",
                "sourceExpr": "$.data.token",
                "varKey": "sessionToken",
            }
        ],
        "assertRules": [
            {
                "assertRuleId": "assert-1",
                "name": "tenant",
                "enabled": True,
                "orderNo": 1,
                "assertSource": "body_jsonpath",
                "targetExpr": "$.data.name",
                "comparator": "eq",
                "expectedValue": "{{tenant}}",
            }
        ],
    }

    result = asyncio.run(ApiCaseRunner().run(snapshot))

    assert result["status"] == "success"
    assert result["success"] is True
    assert result["extractResults"][0]["value"] == "token-1"
    assert result["assertResults"][0]["success"] is True
    assert '"sessionToken":"token-1"' in result["runtimeVarsJson"]
    assert captured_requests[0]["url"] == "http://example.test/acme"


def test_api_collection_runner_reuses_extracted_runtime_vars(monkeypatch):
    captured_requests = []

    async def fake_execute(request, timeout_ms):
        captured_requests.append(request)
        if request["url"].endswith("/login"):
            return {
                "statusCode": 200,
                "headersJson": "{}",
                "body": '{"data":{"token":"token-1"}}',
            }
        return {
            "statusCode": 200,
            "headersJson": "{}",
            "body": '{"ok":true}',
        }

    monkeypatch.setattr("test_worker.api.case_runner.execute_request", fake_execute)

    client = _FakeControlPlaneClient()
    snapshot = {
        "taskId": "task-1",
        "runId": "collection-run-1",
        "collectionRunId": "collection-run-1",
        "collectionId": "collection-1",
        "items": [
            {
                "itemId": "item-1",
                "enabled": True,
                "continueOnFailure": False,
                "caseRun": _case_snapshot(
                    "case-1",
                    "http://example.test/login",
                    "{}",
                    [
                        {
                            "extractRuleId": "extract-1",
                            "name": "token",
                            "enabled": True,
                            "orderNo": 1,
                            "source": "body_jsonpath",
                            "sourceExpr": "$.data.token",
                            "varKey": "sessionToken",
                        }
                    ],
                ),
            },
            {
                "itemId": "item-2",
                "enabled": True,
                "continueOnFailure": False,
                "caseRun": _case_snapshot(
                    "case-2",
                    "http://example.test/profile",
                    '{"X-Session":"old-token"}',
                    [],
                    request_template={
                        "method": "GET",
                        "baseUrl": "http://example.test",
                        "urlTemplate": "/profile",
                        "headersJson": '{"X-Session":"{{sessionToken}}"}',
                        "queryJson": "{}",
                        "bodyType": "none",
                        "bodyJson": "",
                        "bodyText": "",
                        "timeoutMs": 5000,
                    },
                ),
            },
        ],
    }

    result = asyncio.run(ApiCollectionRunner(client).run(snapshot))

    assert result["status"] == "success"
    assert captured_requests[1]["headers"]["X-Session"] == "token-1"
    assert [item["status"] for item in client.completed_items] == ["success", "success"]


def _case_snapshot(
    case_id: str,
    url: str,
    headers_json: str,
    extract_rules: list[dict],
    request_template: dict | None = None,
):
    snapshot = {
        "taskId": "task-1",
        "runId": "",
        "collectionRunId": "collection-run-1",
        "collectionId": "collection-1",
        "caseId": case_id,
        "environmentId": "env-1",
        "runtimeVarsJson": "{}",
        "request": {
            "method": "GET",
            "url": url,
            "headersJson": headers_json,
            "queryJson": "{}",
            "bodyType": "none",
            "body": "",
        },
        "extractRules": extract_rules,
        "assertRules": [],
    }
    if request_template is not None:
        snapshot["requestTemplate"] = request_template
    return snapshot


class _FakeControlPlaneClient:
    def __init__(self):
        self.completed_items = []

    def report_api_collection_item_started(self, task_id, item_id, payload):
        return None

    def report_api_collection_item_completed(self, task_id, item_id, payload):
        self.completed_items.append(payload)


class _FileClient:
    def __init__(self, contents):
        self.contents = contents
        self.calls = []
        self.completed_items = []

    def download_api_case_file(self, task_id, file_id, max_bytes):
        self.calls.append((task_id, file_id, max_bytes))
        return self.contents[file_id]

    def report_api_collection_item_started(self, task_id, item_id, payload):
        return None

    def report_api_collection_item_completed(self, task_id, item_id, payload):
        self.completed_items.append(payload)


def _multipart_snapshot(files, *, runtime_vars="{}", body_json='{"remark":"{{note}}"}'):
    return {
        "taskId": "task-1",
        "runId": "run-1",
        "caseId": "case-1",
        "collectionId": "collection-1",
        "environmentId": "env-1",
        "runtimeVarsJson": runtime_vars,
        "requestTemplate": {
            "method": "POST",
            "baseUrl": "http://example.test",
            "urlTemplate": "/upload",
            "headersJson": '{"Content-Type":"multipart/form-data","X-Trace":"1"}',
            "queryJson": '{"tenant":"acme"}',
            "bodyType": "multipart",
            "bodyJson": body_json,
            "bodyText": "",
            "timeoutMs": 5000,
            "files": files,
        },
        "extractRules": [],
        "assertRules": [],
    }


def _file_meta(
    content: bytes, *, field="file", file_id="file-1", filename="payload.bin"
):
    return {
        "field": field,
        "fileId": file_id,
        "filename": filename,
        "contentType": "application/octet-stream",
        "size": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
    }


def test_api_case_runner_encodes_multipart_text_and_file_parts(monkeypatch):
    captured = []

    async def fake_execute(request, timeout_ms):
        captured.append(request)
        return {"statusCode": 200, "headersJson": "{}", "body": "{}"}

    monkeypatch.setattr("test_worker.api.case_runner.execute_request", fake_execute)
    content = b"file-bytes"
    client = _FileClient({"file-1": content})

    result = asyncio.run(
        ApiCaseRunner(client).run(
            _multipart_snapshot([_file_meta(content)], runtime_vars='{"note":"hello"}')
        )
    )

    assert result["status"] == "success"
    request = captured[0]
    header = request["headers"]["Content-Type"]
    assert header.startswith("multipart/form-data; boundary=")
    assert sorted(key.lower() for key in request["headers"]) == [
        "content-type",
        "x-trace",
    ]
    assert "files" not in request
    assert "multipart" not in request
    body = request["content"]
    boundary = header.split("boundary=", 1)[1]
    assert body.endswith(f"--{boundary}--\r\n".encode())
    assert b'name="remark"' in body
    assert b"hello" in body
    assert b'name="file"; filename="payload.bin"' in body
    assert content in body
    assert result["request"]["files"][0]["fileId"] == "file-1"
    assert "Content-Type" not in json.loads(result["request"]["headersJson"])
    assert client.calls == [("task-1", "file-1", 50 * 1024 * 1024)]


def test_api_case_runner_keeps_zero_file_multipart_body(monkeypatch):
    captured = []

    async def fake_execute(request, timeout_ms):
        captured.append(request)
        return {"statusCode": 400, "headersJson": "{}", "body": "{}"}

    monkeypatch.setattr("test_worker.api.case_runner.execute_request", fake_execute)

    result = asyncio.run(
        ApiCaseRunner().run(_multipart_snapshot([], body_json='{"remark":"no file"}'))
    )

    assert result["status"] == "success"
    request = captured[0]
    header = request["headers"]["Content-Type"]
    assert header.startswith("multipart/form-data; boundary=")
    boundary = header.split("boundary=", 1)[1]
    assert b'name="remark"' in request["content"]
    assert b"no file" in request["content"]
    assert request["content"].endswith(f"--{boundary}--\r\n".encode())


def test_api_case_runner_reports_multipart_file_problems(monkeypatch):
    async def fake_execute(request, timeout_ms):
        raise AssertionError("unsendable multipart must not reach the network")

    monkeypatch.setattr("test_worker.api.case_runner.execute_request", fake_execute)

    unbound = asyncio.run(
        ApiCaseRunner().run(_multipart_snapshot([{"field": "file", "fileId": ""}]))
    )
    assert unbound["status"] == "error"
    assert "尚未绑定" in unbound["errorMessage"]

    offline = asyncio.run(
        ApiCaseRunner().run(_multipart_snapshot([_file_meta(b"content")]))
    )
    assert offline["status"] == "error"
    assert "离线模式" in offline["errorMessage"]

    short = _file_meta(b"content")
    short["size"] = len(b"content") + 1
    result = asyncio.run(
        ApiCaseRunner(_FileClient({"file-1": b"content"})).run(
            _multipart_snapshot([short])
        )
    )
    assert result["status"] == "error"
    assert "大小校验失败" in result["errorMessage"]

    tampered = _file_meta(b"content")
    tampered["sha256"] = "f" * 64
    result = asyncio.run(
        ApiCaseRunner(_FileClient({"file-1": b"content"})).run(
            _multipart_snapshot([tampered])
        )
    )
    assert result["status"] == "error"
    assert "摘要校验失败" in result["errorMessage"]


def test_collection_runner_caches_multipart_files_across_cases(monkeypatch):
    captured = []

    async def fake_execute(request, timeout_ms):
        captured.append(request)
        return {"statusCode": 200, "headersJson": "{}", "body": "{}"}

    monkeypatch.setattr("test_worker.api.case_runner.execute_request", fake_execute)
    content = b"shared-bytes"
    client = _FileClient({"file-1": content})
    metadata = _file_meta(content)
    items = []
    for index in (1, 2):
        case_run = _multipart_snapshot([metadata])
        case_run["caseId"] = f"case-{index}"
        items.append(
            {
                "itemId": f"item-{index}",
                "enabled": True,
                "continueOnFailure": False,
                "caseRun": case_run,
            }
        )
    snapshot = {
        "taskId": "task-1",
        "runId": "collection-run-1",
        "collectionRunId": "collection-run-1",
        "collectionId": "collection-1",
        "items": items,
    }

    result = asyncio.run(ApiCollectionRunner(client).run(snapshot))

    assert result["status"] == "success"
    assert len(captured) == 2
    assert client.calls == [("task-1", "file-1", 50 * 1024 * 1024)]
    assert all(item["status"] == "success" for item in client.completed_items)


class _RejectingFileClient:
    def __init__(self, status: int) -> None:
        self.status = status

    def download_api_case_file(self, task_id, file_id, max_bytes):
        raise ControlPlaneRequestError(
            "GET", f"/tasks/{task_id}/files/{file_id}", self.status
        )


def test_missing_attachment_fails_the_case_instead_of_ending_the_run():
    content = b"file-bytes"
    result = asyncio.run(
        ApiCaseRunner(_RejectingFileClient(404)).run(
            _multipart_snapshot([_file_meta(content)])
        )
    )

    assert result["status"] == "error"
    assert "测试文件不可用" in result["errorMessage"]


@pytest.mark.parametrize("status", [403, 409, 410])
def test_lost_lease_during_file_download_ends_the_run(status):
    content = b"file-bytes"
    with pytest.raises(ExecutionLeaseLost):
        asyncio.run(
            ApiCaseRunner(_RejectingFileClient(status)).run(
                _multipart_snapshot([_file_meta(content)])
            )
        )
