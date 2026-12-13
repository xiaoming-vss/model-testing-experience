from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import replace

import httpx
import pytest

from test_worker.contracts.parsing import (
    parse_case_run_snapshot,
    parse_snapshot_response,
    parse_suite_run_snapshot,
    parse_ui_task,
)
from test_worker.contracts.types import (
    UiCaseRunResult,
    UiCaseSnapshot,
    UiSuiteItemRunResult,
    UiSuiteRunResult,
    UiSuiteItemStartedPayload,
    UiTaskHeartbeatPayload,
    UiTaskStartedPayload,
    WorkerConfig,
)
from test_worker.control_plane.client import (
    ClaimedTask,
    ControlPlaneClient,
    ControlPlaneRequestError,
    ExecutionLeaseLost,
)
from test_worker.ui.step_normalizer import normalize_case_steps


class FakeHttpClient:
    def __init__(self, response: httpx.Response) -> None:
        self.response = response

    def request(
        self, method: str, pathname: str, json: dict | None = None, **kwargs
    ) -> httpx.Response:
        return self.response

    def post(self, pathname: str, json: dict | None = None) -> httpx.Response:
        return self.response


def _config() -> WorkerConfig:
    return WorkerConfig(
        mode="poll",
        worker_id="worker-a",
        control_plane_base_url="http://control-plane",
        worker_token="token",
        poll_interval_ms=3000,
        request_timeout_ms=15000,
        heartbeat_interval_ms=10000,
        artifacts_root_dir="./artifacts",
        trace_enabled=True,
        snapshot_file="",
    )


def _mock_snapshot(client, route, *, follow_redirects=False):
    client._snapshot_client = lambda: httpx.AsyncClient(
        base_url=client._config.control_plane_base_url,
        headers={"X-Worker-Token": client._config.worker_token},
        transport=httpx.MockTransport(route),
        follow_redirects=follow_redirects,
    )


def test_claim_api_task_unwraps_standard_success_envelope() -> None:
    client = ControlPlaneClient(_config())
    request = httpx.Request(
        "POST", "http://control-plane/internal/api-worker/tasks/claim"
    )
    client._client = FakeHttpClient(
        httpx.Response(
            200,
            json={
                "code": 0,
                "message": "success",
                "data": {
                    "taskId": "task-1",
                    "taskType": "api_case_debug",
                    "runId": "run-1",
                    "workerId": "echoed worker",
                    "leaseProof": "fixture-proof",
                    "caseId": "case-1",
                    "leaseSeconds": 60,
                },
            },
            request=request,
        )
    )

    task = client.claim_api_task()

    assert task is not None
    assert task.payload["taskId"] == "task-1"
    assert task.payload["taskType"] == "api_case_debug"
    assert task.snapshot_headers == {
        "X-Worker-Id": "echoed worker",
        "X-Run-Id": "run-1",
        "X-Worker-Lease-Proof": "fixture-proof",
    }
    assert "leaseProof" not in task.payload
    assert "fixture-proof" not in repr(task)


def test_parse_ui_task_ignores_unknown_claim_fields() -> None:
    task = parse_ui_task(
        {
            "taskId": "task-1",
            "taskType": "suite_run",
            "runId": "run-1",
            "leaseSeconds": 60,
            "futureClaimField": True,
        }
    )

    assert task.task_id == "task-1"
    assert task.task_type == "suite_run"
    assert task.lease_seconds == 60
    assert not hasattr(task, "futureClaimField")


def test_parse_ui_case_run_snapshot_keeps_screenshot_policy() -> None:
    snapshot = parse_case_run_snapshot(
        {
            "taskId": "task-1",
            "runId": "run-1",
            "suite": {
                "suiteId": "suite-1",
                "name": "Login Suite",
                "screenshotPolicy": "after_each_step",
            },
            "case": {
                "caseId": "case-1",
                "suiteId": "suite-1",
                "name": "Login",
                "stepsJson": [],
            },
        }
    )

    assert snapshot is not None
    assert snapshot.suite is not None
    assert snapshot.suite.screenshot_policy == "after_each_step"
    assert snapshot.case.steps_json == []


def test_parse_ui_suite_run_snapshot_defaults_screenshot_policy() -> None:
    snapshot = parse_suite_run_snapshot(
        {
            "taskId": "task-1",
            "runId": "run-1",
            "suite": {
                "suiteId": "suite-1",
                "name": "Login Suite",
            },
            "items": [],
        },
        default_screenshot_policy="on_failure",
    )

    assert snapshot is not None
    assert snapshot.suite is not None
    assert snapshot.suite.screenshot_policy == "on_failure"


def test_snapshot_parser_ignores_unknown_control_plane_fields() -> None:
    snapshot = parse_snapshot_response(
        {
            "taskType": "case_debug",
            "futureTopLevel": True,
            "caseRun": {
                "taskId": "task-1",
                "runId": "run-1",
                "futureRunField": "ignored",
                "case": {
                    "caseId": "case-1",
                    "name": "Login",
                    "steps": [
                        {
                            "keyword": "click",
                            "futureStepField": "ignored",
                        }
                    ],
                    "futureCaseField": "ignored",
                },
            },
        },
        default_task_id="task-fallback",
    )

    assert snapshot.case_run is not None
    assert snapshot.case_run.task_id == "task-1"
    assert snapshot.case_run.case.steps is not None
    assert snapshot.case_run.case.steps[0].keyword == "click"
    assert not hasattr(snapshot.case_run.case.steps[0], "futureStepField")
    assert not hasattr(snapshot.case_run.case, "futureCaseField")
    assert not hasattr(snapshot.case_run, "futureRunField")


def test_explicit_steps_and_steps_json_read_a_step_the_same_way() -> None:
    step = {
        "keyword": "input",
        "orderNo": 2,
        "locatorType": "css",
        "saveTo": [{"name": "token", "source": "value"}],
    }

    from_steps = parse_case_run_snapshot(
        {"case": {"caseId": "c", "name": "n", "steps": [step]}}
    )
    from_json = normalize_case_steps(
        UiCaseSnapshot(case_id="c", name="n", steps_json=[step])
    )

    # The explicit path used to drop saveTo, so its extractions silently never ran.
    assert from_steps is not None and from_steps.case.steps == from_json
    assert from_json[0].save_to == [{"name": "token", "source": "value"}]


@pytest.mark.parametrize("save_to", ["token", [{"name": "token"}, "x"]])
def test_a_step_whose_save_to_is_not_an_object_array_is_refused(save_to) -> None:
    step = {"keyword": "input", "saveTo": save_to}

    with pytest.raises(ValueError, match="步骤 1 的 saveTo 必须是对象数组"):
        parse_case_run_snapshot({"case": {"caseId": "c", "name": "n", "steps": [step]}})
    with pytest.raises(ValueError, match="步骤 1 的 saveTo 必须是对象数组"):
        normalize_case_steps(UiCaseSnapshot(case_id="c", name="n", steps_json=[step]))


def test_serialization_keeps_local_path_until_artifact_publication(tmp_path) -> None:
    config = replace(
        _config(),
        artifacts_root_dir=str(tmp_path),
    )
    client = ControlPlaneClient(config)

    result = client._to_camel_case(
        {
            "step_results": [
                {
                    "screenshot_path": str(tmp_path / "run 1" / "step 1.png"),
                }
            ],
        }
    )

    assert result["stepResults"][0]["screenshotPath"] == str(
        tmp_path / "run 1" / "step 1.png"
    )


def test_ui_case_snapshot_parses_suite_browser_settings() -> None:
    client = ControlPlaneClient(_config())
    _mock_snapshot(
        client,
        lambda _request: httpx.Response(
            200,
            json={
                "taskType": "case_debug",
                "caseRun": {
                    "taskId": "task-1",
                    "runId": "run-1",
                    "suite": {
                        "suiteId": "suite-1",
                        "name": "suite",
                        "headless": False,
                        "slowMoMs": 30,
                        "viewportWidth": 1366,
                        "viewportHeight": 768,
                        "defaultStepTimeoutMs": 9000,
                        "screenshotPolicy": "after_each_step",
                    },
                    "case": {
                        "caseId": "case-1",
                        "name": "case",
                        "steps": [],
                    },
                },
            },
        ),
    )

    snapshot = asyncio.run(client.get_task_snapshot("task-1", {}, lambda: 10))

    assert snapshot.case_run is not None
    assert snapshot.case_run.suite is not None
    assert snapshot.case_run.suite.headless is False
    assert snapshot.case_run.suite.slow_mo_ms == 30
    assert snapshot.case_run.suite.viewport_width == 1366
    assert snapshot.case_run.suite.viewport_height == 768
    assert snapshot.case_run.suite.default_step_timeout_ms == 9000
    assert snapshot.case_run.suite.screenshot_policy == "after_each_step"


def test_ui_suite_snapshot_uses_outer_task_id_and_suite_run_id() -> None:
    client = ControlPlaneClient(_config())
    _mock_snapshot(
        client,
        lambda _request: httpx.Response(
            200,
            json={
                "taskType": "suite_run",
                "suiteRun": {
                    "suiteRunId": "suite-run-1",
                    "suite": {
                        "suiteId": "suite-1",
                        "name": "suite",
                    },
                    "items": [
                        {
                            "itemId": "item-1",
                            "continueOnFailure": False,
                            "case": {
                                "caseId": "case-1",
                                "name": "case",
                                "steps": [],
                            },
                        }
                    ],
                },
            },
        ),
    )

    snapshot = asyncio.run(client.get_task_snapshot("task-1", {}, lambda: 10))

    assert snapshot.suite_run is not None
    assert snapshot.suite_run.task_id == "task-1"
    assert snapshot.suite_run.run_id == "suite-run-1"


def test_request_error_keeps_route_and_status_without_response_body() -> None:
    client = ControlPlaneClient(_config())
    request = httpx.Request(
        "GET", "http://control-plane/internal/ui-worker/tasks/task-1/snapshot"
    )
    client._client = FakeHttpClient(
        httpx.Response(
            500,
            text='{"code":"INTERNAL_ERROR","message":"SECRET-MARKER response body"}',
            request=request,
        )
    )

    with pytest.raises(ControlPlaneRequestError) as caught:
        client._request("GET", "/internal/ui-worker/tasks/task-1/snapshot")

    message = str(caught.value)
    assert "GET" in message
    assert "/internal/ui-worker/tasks/task-1/snapshot" in message
    assert "500" in message
    assert "server error" in message
    assert "code=INTERNAL_ERROR" in message
    assert "SECRET-MARKER" not in message


def test_request_error_without_json_code_uses_generic_status_text() -> None:
    client = ControlPlaneClient(_config())
    request = httpx.Request(
        "PATCH", "http://control-plane/internal/ui-worker/tasks/task-1"
    )
    client._client = FakeHttpClient(
        httpx.Response(400, text="SECRET-MARKER raw body", request=request)
    )

    with pytest.raises(ControlPlaneRequestError) as caught:
        client._request("PATCH", "/internal/ui-worker/tasks/task-1?token=SECRET-MARKER")

    message = str(caught.value)
    assert "PATCH /internal/ui-worker/tasks/task-1 -> 400 bad request" in message
    assert "SECRET-MARKER" not in message
    assert "code=" not in message


def test_claim_next_task_error_uses_safe_message() -> None:
    client = ControlPlaneClient(_config())
    request = httpx.Request(
        "POST", "http://control-plane/internal/api-worker/tasks/claim-next"
    )
    client._client = FakeHttpClient(
        httpx.Response(503, text="SECRET-MARKER unavailable", request=request)
    )

    with pytest.raises(ControlPlaneRequestError) as caught:
        client.claim_next_task()

    message = str(caught.value)
    assert "POST /internal/api-worker/tasks/claim-next -> 503 server error" in message
    assert "SECRET-MARKER" not in message


def test_control_plane_error_constructor_drops_unsafe_error_codes() -> None:
    error = ControlPlaneRequestError(
        "GET", "/task?token=SECRET-MARKER", 403, "BAD CODE"
    )

    assert error.status_code == 403
    assert error.pathname == "/task"
    assert error.error_code == ""
    assert "SECRET-MARKER" not in str(error)
    assert "BAD CODE" not in str(error)


class RecordingHttpClient(FakeHttpClient):
    """Keeps every request body so a test can read the keys that go over the wire."""

    def __init__(self, response: httpx.Response) -> None:
        super().__init__(response)
        self.bodies: list[dict | None] = []

    def request(
        self, method: str, pathname: str, json: dict | None = None
    ) -> httpx.Response:
        self.bodies.append(json)
        return self.response


def test_ui_lifecycle_payloads_use_camel_case_keys_like_every_other_payload() -> None:
    client = ControlPlaneClient(_config())
    http = RecordingHttpClient(
        httpx.Response(204, request=httpx.Request("POST", "http://control-plane/x"))
    )
    client._client = http

    client.report_task_started(
        "task-1", UiTaskStartedPayload(worker_id="worker-a", started_at="t0")
    )
    client.report_task_heartbeat(
        "task-1", UiTaskHeartbeatPayload(worker_id="worker-a", heartbeat_at="t1")
    )
    client.report_suite_item_started(
        "task-1",
        "item-1",
        UiSuiteItemStartedPayload(run_id="run-1", case_id="case-1", started_at="t2"),
    )

    assert http.bodies == [
        {"workerId": "worker-a", "startedAt": "t0"},
        {"workerId": "worker-a", "heartbeatAt": "t1"},
        {
            "workerId": "worker-a",
            "runId": "run-1",
            "caseId": "case-1",
            "startedAt": "t2",
        },
    ]


def test_ui_completion_uses_the_control_plane_fields(monkeypatch, tmp_path) -> None:
    client = ControlPlaneClient(replace(_config(), artifacts_root_dir=str(tmp_path)))
    sent = {}
    monkeypatch.setattr(
        client,
        "_request",
        lambda method, path, body, **kwargs: sent.update({path: body}),
    )
    outcome = {
        "run_id": "run-1",
        "status": "success",
        "success": True,
        "started_at": "t0",
        "finished_at": "t1",
        "duration_ms": 10,
    }
    client.report_task_completed(
        "task-1", UiCaseRunResult(task_id="task-1", case_id="case-1", **outcome)
    )
    client.report_task_completed(
        "task-2", UiSuiteRunResult(task_id="task-2", **outcome)
    )
    client.report_suite_item_completed(
        "task-2",
        "item-1",
        UiSuiteItemRunResult(case_id="case-1", **outcome),
    )
    assert len(sent) == 3
    for payload in sent.values():
        assert payload["status"] == "success"
        assert {"currentUrl", "suiteId", "itemId"}.isdisjoint(payload)


def test_transport_failure_is_a_control_plane_error_without_the_exception_text() -> (
    None
):
    class DisconnectingHttpClient:
        def request(
            self, method: str, pathname: str, json: dict | None = None
        ) -> httpx.Response:
            raise httpx.ConnectError(
                "SECRET-MARKER https://user:pass@control-plane/internal",
                request=httpx.Request("GET", "http://control-plane/internal"),
            )

    client = ControlPlaneClient(_config())
    client._client = DisconnectingHttpClient()

    with pytest.raises(ControlPlaneRequestError) as caught:
        client._request("GET", "/internal/ui-worker/tasks/task-1/snapshot")

    assert caught.value.status_code == 0
    assert str(caught.value) == (
        "control plane request failed: GET /internal/ui-worker/tasks/task-1/snapshot"
        " -> 0 no response"
    )


@pytest.mark.parametrize("status, expected", [(204, None), (404, NotImplemented)])
def test_claim_next_task_reports_an_empty_queue_and_an_older_server(
    status, expected
) -> None:
    client = ControlPlaneClient(_config())
    client._client = FakeHttpClient(
        httpx.Response(
            status, request=httpx.Request("POST", "http://control-plane/claim-next")
        )
    )

    assert client.claim_next_task() is expected


def test_claim_next_task_returns_the_unwrapped_task() -> None:
    client = ControlPlaneClient(_config())
    client._client = FakeHttpClient(
        httpx.Response(
            200,
            json={"code": 0, "data": {"taskId": "task-1", "domain": "ui"}},
            request=httpx.Request("POST", "http://control-plane/claim-next"),
        )
    )

    assert client.claim_next_task() == ClaimedTask(
        {"taskId": "task-1", "domain": "ui"}, {}
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"workerId": "w" * 121},
        {"workerId": "worker,other"},
        {"workerId": "worker "},
        {"workerId": "\u00a0worker"},
        {"workerId": None},
        {"runId": "r" * 65},
        {"runId": "run\tinside"},
        {"runId": "run\x7f"},
        {"runId": 3},
        {"taskId": "t" * 65},
        {"leaseProof": None},
        {"leaseProof": ""},
        {"leaseProof": "p" * 101},
        {"leaseProof": "fixture-proof\r\nother"},
    ],
)
def test_invalid_negotiated_identity_cannot_become_a_legacy_claim(overrides):
    client = ControlPlaneClient(_config())
    claim = {"taskId": "task", "runId": "run", "leaseProof": "fixture-proof"}
    request = httpx.Request(
        "POST", "http://control-plane/internal/ui-worker/tasks/claim"
    )
    client._client = FakeHttpClient(
        httpx.Response(200, request=request, json={**claim, **overrides})
    )

    with pytest.raises(ValueError, match="^invalid negotiated snapshot identity$"):
        client.claim_task()


@pytest.mark.parametrize(
    "worker_id, restore_identity",
    [("legacy,worker", False), ("老 worker", False), ("valid worker", True)],
)
def test_legacy_claim_preserves_the_original_worker_value(worker_id, restore_identity):
    config = replace(_config(), worker_id=worker_id)
    client = ControlPlaneClient(config)

    def route(request):
        if request.method == "POST":
            assert json.loads(request.content)["workerId"] == worker_id
            config.worker_id = "changed-after-claim-request"
            return httpx.Response(200, json={"taskId": "task", "runId": "parent"})
        assert request.headers.get("X-Worker-Id") == (
            worker_id if restore_identity else None
        )
        assert request.headers.get("X-Run-Id") == (
            "parent" if restore_identity else None
        )
        assert "X-Worker-Lease-Proof" not in request.headers
        assert request.headers["X-Worker-Token"] == "token"
        return httpx.Response(200, json={"caseRun": {"runId": "parent"}})

    with httpx.Client(
        base_url=config.control_plane_base_url,
        headers={"X-Worker-Token": config.worker_token},
        transport=httpx.MockTransport(route),
    ) as http:
        client._client = http
        task = client.claim_api_task()
        assert task is not None
        _mock_snapshot(client, route)
        assert asyncio.run(
            client.get_api_task_snapshot("task", task.snapshot_headers, lambda: 10)
        )


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 410, 422])
def test_snapshot_rejection_keeps_the_protocol_and_sanitizes_errors(status):
    client = ControlPlaneClient(_config())
    headers = {
        "X-Worker-Id": "worker",
        "X-Run-Id": "parent",
        "X-Worker-Lease-Proof": "1234567",
    }
    calls = []

    def route(request):
        calls.append(request)
        return httpx.Response(
            status,
            json={"code": headers["X-Worker-Lease-Proof"], "message": "body-marker"},
        )

    _mock_snapshot(client, route)
    with pytest.raises(ControlPlaneRequestError) as caught:
        asyncio.run(client.get_api_task_snapshot("task", headers, lambda: 10))

    assert caught.value.status_code == status
    assert "1234567" not in str(caught.value)
    assert "body-marker" not in str(caught.value)
    assert len(calls) == 1
    assert calls[0].headers["X-Worker-Lease-Proof"] == "1234567"
    assert not calls[0].url.query


@pytest.mark.parametrize("first_status", [None, 429, 503])
@pytest.mark.parametrize("expires_during_backoff", [False, True])
def test_snapshot_retry_is_limited_to_the_original_window(
    monkeypatch, first_status, expires_during_backoff
):
    client = ControlPlaneClient(_config())
    headers = {
        "X-Worker-Id": "worker",
        "X-Run-Id": "parent",
        "X-Worker-Lease-Proof": "fixture-proof",
    }
    calls = []
    window = 1.0

    async def backoff(seconds):
        nonlocal window
        window = 0.0 if expires_during_backoff else window - seconds

    def route(request):
        calls.append(request)
        if len(calls) == 1:
            if first_status is None:
                raise httpx.ReadError("opaque error from the socket")
            return httpx.Response(first_status)
        return httpx.Response(200, json={"taskType": "api_case_debug"})

    monkeypatch.setattr("test_worker.control_plane.client.sleep", backoff)
    _mock_snapshot(client, route)
    request = client.get_api_task_snapshot("task", headers, lambda: window)
    if expires_during_backoff:
        with pytest.raises(ExecutionLeaseLost):
            asyncio.run(request)
    else:
        assert asyncio.run(request) == {"taskType": "api_case_debug"}

    assert [request.extensions["timeout"]["read"] for request in calls] == (
        [1.0] if expires_during_backoff else [1.0, 0.8]
    )
    assert all(
        request.headers["X-Worker-Lease-Proof"] == "fixture-proof" for request in calls
    )


def test_snapshot_headers_are_not_forwarded_to_a_redirect_or_file_request():
    config = _config()
    client = ControlPlaneClient(config)
    calls = []
    headers = {
        "X-Worker-Id": "worker",
        "X-Run-Id": "parent",
        "X-Worker-Lease-Proof": "fixture-proof",
    }

    def route(request):
        calls.append(request)
        if request.url.path.endswith("/snapshot"):
            return httpx.Response(
                302, headers={"Location": "https://storage.example/signed-file"}
            )
        return httpx.Response(200, content=b"file")

    _mock_snapshot(client, route, follow_redirects=True)
    with httpx.Client(
        base_url=config.control_plane_base_url,
        follow_redirects=True,
        headers={"X-Worker-Token": config.worker_token},
        transport=httpx.MockTransport(route),
    ) as http:
        client._client = http
        with pytest.raises(ControlPlaneRequestError) as caught:
            asyncio.run(client.get_api_task_snapshot("task", headers, lambda: 10))
        assert caught.value.status_code == 302
        assert client.download_api_case_file("task", "file", 4) == b"file"

    assert len(calls) == 2
    assert all(request.url.host == "control-plane" for request in calls)
    assert calls[0].headers["X-Worker-Lease-Proof"] == "fixture-proof"
    assert all(key not in calls[1].headers for key in headers)
    assert calls[1].url.params == httpx.QueryParams({"workerId": config.worker_id})


class _StreamResponse:
    def __init__(self, response: httpx.Response) -> None:
        self.response = response

    def __enter__(self) -> httpx.Response:
        return self.response

    def __exit__(self, *args) -> bool:
        return False


class FakeStreamClient:
    def __init__(self, responses: list[httpx.Response]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str, dict | None]] = []

    def stream(self, method: str, pathname: str, params: dict | None = None):
        self.calls.append((method, pathname, params))
        return _StreamResponse(self.responses.pop(0))


def test_download_api_case_file_streams_and_verifies_sha256() -> None:
    content = b"multipart-file-bytes"
    client = ControlPlaneClient(_config())
    transport = FakeStreamClient(
        [
            httpx.Response(
                200,
                content=content,
                headers={"X-Content-SHA256": hashlib.sha256(content).hexdigest()},
            )
        ]
    )
    client._client = transport

    assert client.download_api_case_file("task-1", "file-1", 1024) == content
    assert transport.calls == [
        (
            "GET",
            "/internal/api-worker/tasks/task-1/files/file-1",
            {"workerId": "worker-a"},
        )
    ]


def test_download_api_case_file_rejects_bad_digest_and_oversize() -> None:
    client = ControlPlaneClient(_config())
    client._client = FakeStreamClient(
        [
            httpx.Response(
                200, content=b"content", headers={"X-Content-SHA256": "f" * 64}
            )
        ]
    )
    with pytest.raises(ValueError, match="摘要校验失败"):
        client.download_api_case_file("task-1", "file-1", 1024)

    client._client = FakeStreamClient([httpx.Response(200, content=b"content")])
    with pytest.raises(ValueError, match="下载大小限制"):
        client.download_api_case_file("task-1", "file-1", 3)


def test_download_api_case_file_retries_server_errors_once() -> None:
    content = b"retried"
    client = ControlPlaneClient(_config())
    transport = FakeStreamClient(
        [
            httpx.Response(503),
            httpx.Response(
                200,
                content=content,
                headers={"X-Content-SHA256": hashlib.sha256(content).hexdigest()},
            ),
        ]
    )
    client._client = transport

    assert client.download_api_case_file("task-1", "file-1", 1024) == content
    assert len(transport.calls) == 2


def test_download_api_case_file_fails_fast_when_lease_is_lost() -> None:
    client = ControlPlaneClient(_config())
    transport = FakeStreamClient([httpx.Response(404)])
    client._client = transport

    with pytest.raises(ControlPlaneRequestError) as caught:
        client.download_api_case_file("task-1", "file-1", 1024)

    assert caught.value.status_code == 404
    assert len(transport.calls) == 1


@pytest.mark.parametrize("task_type", [None, "unknown", "api_case_debug"])
def test_unknown_ui_task_never_defaults_to_case_debug(task_type):
    with pytest.raises(ValueError, match="未知 UI 任务类型"):
        parse_ui_task({"taskType": task_type})
    with pytest.raises(ValueError, match="未知 UI 任务类型"):
        parse_snapshot_response({"taskType": task_type, "caseRun": {"runId": "r"}})


@pytest.mark.parametrize(
    "snapshot",
    [
        {"taskId": "wrong"},
        {"caseRun": {"runId": "wrong"}},
        {"suiteRun": {"suiteRunId": "wrong"}},
        {"collectionRun": {"taskId": "wrong"}},
    ],
)
def test_snapshot_must_match_claimed_parent(snapshot):
    client = ControlPlaneClient(_config())
    _mock_snapshot(client, lambda _: httpx.Response(200, json=snapshot))
    with pytest.raises(ValueError, match="领取任务不一致"):
        asyncio.run(
            client.get_api_task_snapshot("task", {"X-Run-Id": "parent"}, lambda: 10)
        )
