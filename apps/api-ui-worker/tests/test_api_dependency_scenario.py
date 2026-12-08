"""Run frozen API dependency scenarios against an isolated HTTP service."""

import asyncio
import json
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any

import pytest

from test_worker.api.collection_runner import ApiCollectionRunner
from test_worker.api.scenario_runtime import build_scenario_request


class ResultSink:
    def __init__(self) -> None:
        self.results: list[dict[str, Any]] = []

    def report_api_collection_item_started(self, *args: Any) -> None:
        pass

    def report_api_collection_item_completed(
        self, task_id: str, item_id: str, payload: dict[str, Any]
    ) -> None:
        self.results.append(payload)


def run_fixture(
    snapshot: dict[str, Any], mode: str
) -> tuple[list[tuple[str, str, Any]], list[str], str]:
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.reply()

        def do_GET(self) -> None:
            self.reply()

        def log_message(self, format: str, *args: Any) -> None:
            pass

        def reply(self) -> None:
            data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            received.append(
                (self.command, self.path, json.loads(data) if data else None)
            )
            status = 200
            if self.path == "/tasks":
                body: Any = {"id": None if mode == "empty_id" else 541}
                status = 500 if mode == "http_failed" else 200
            elif self.path == "/tasks/541":
                body = {"id": 541, "title": "isolated task"}
            elif self.path == "/tasks/541/jobs":
                body = (
                    []
                    if mode == "empty_jobs"
                    else [{"id": "611" if mode == "bad_job_type" else 611}]
                )
            elif self.path == "/tasks/541/video-data":
                body = {"id": 703}
            elif self.path == "/video-data/703":
                body = {
                    "id": 703,
                    "status": "PROCESSING" if mode == "not_ready" else "READY",
                }
            elif self.path == "/video-data/slice/703":
                body = {"id": 704}
            else:
                body = {}
                status = 404
            encoded = json.dumps({"metadata": body}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            source = deepcopy(snapshot)
            for item in source["items"]:
                item["caseRun"]["requestTemplate"]["baseUrl"] = (
                    f"http://127.0.0.1:{server.server_port}"
                )
            sink = ResultSink()
            result = asyncio.run(ApiCollectionRunner(sink).run(source))
        finally:
            server.shutdown()
            thread.join()
    return received, [item["status"] for item in sink.results], result["status"]


def build_step(
    name: str,
    method: str,
    path: str,
    *,
    inputs: tuple[tuple[str, list[str]], ...] = (),
    output: tuple[str, str] | None = None,
    state: tuple[str, str] | None = None,
) -> dict[str, Any]:
    rules = [
        {"assertSource": "status_code", "comparator": "eq", "expectedValue": "200"}
    ]
    if state:
        rules.append(
            {
                "assertSource": "body_jsonpointer",
                "targetExpr": state[0],
                "comparator": "json_eq",
                "expectedValue": state[1],
            }
        )
    return {
        "itemId": name,
        "caseRun": {
            "caseId": name,
            "requestTemplate": {
                "method": method,
                "urlTemplate": path,
                "timeoutMs": 2000,
                "bodyType": "json" if name == "collect" else "none",
                "scenarioStepId": name,
                "scenarioBindings": [
                    {"name": key, "target": target, "valueType": "integer"}
                    for key, target in inputs
                ],
            },
            "extractRules": [
                {
                    "source": "body_jsonpointer",
                    "sourceExpr": output[0],
                    "varKey": output[1],
                    "valueType": "integer",
                }
            ]
            if output
            else [],
            "assertRules": rules,
        },
    }


@pytest.mark.parametrize(
    ("mode", "count", "statuses"),
    [
        ("ok", 5, ["success"] * 5),
        ("http_failed", 1, ["failed"] + ["skipped"] * 4),
        ("empty_id", 1, ["failed"] + ["skipped"] * 4),
        ("empty_jobs", 2, ["success", "failed"] + ["skipped"] * 3),
        ("bad_job_type", 2, ["success", "failed"] + ["skipped"] * 3),
        ("not_ready", 4, ["success"] * 3 + ["failed", "skipped"]),
    ],
)
def test_typed_scenario_stops_after_failed_prerequisite(mode, count, statuses):
    snapshot = {
        "taskId": "fixture",
        "items": [
            build_step("create", "POST", "/tasks", output=("/metadata/id", "task")),
            build_step(
                "jobs",
                "POST",
                "/tasks/{id}/jobs",
                inputs=(("task", ["path", "id"]),),
                output=("/metadata/0/id", "job"),
            ),
            build_step(
                "collect",
                "POST",
                "/tasks/{id}/video-data",
                inputs=(("task", ["path", "id"]), ("job", ["body", "jobId"])),
                output=("/metadata/id", "data"),
            ),
            build_step(
                "check",
                "GET",
                "/video-data/{dataId}",
                inputs=(("data", ["path", "dataId"]),),
                state=("/metadata/status", "READY"),
            ),
            build_step(
                "slice",
                "POST",
                "/video-data/slice/{dataId}",
                inputs=(("data", ["path", "dataId"]),),
            ),
        ],
    }
    received, actual, overall = run_fixture(snapshot, mode)
    assert actual == statuses
    assert len(received) == count
    assert overall == ("success" if mode == "ok" else "failed")
    if count >= 3:
        assert received[2] == ("POST", "/tasks/541/video-data", {"jobId": 611})
    if mode == "empty_jobs":
        assert received == [("POST", "/tasks", None), ("POST", "/tasks/541/jobs", None)]
    if mode == "ok":
        assert received[-1] == ("POST", "/video-data/slice/703", None)


def test_scenario_fails_before_http_when_downstream_value_was_never_produced():
    snapshot = {
        "taskId": "fixture",
        "items": [
            build_step("create", "POST", "/tasks"),
            build_step(
                "detail", "GET", "/tasks/{id}", inputs=(("task", ["path", "id"]),)
            ),
        ],
    }
    received, statuses, overall = run_fixture(snapshot, "ok")
    assert received == [("POST", "/tasks", None)]
    assert statuses == ["success", "error"]
    assert overall == "error"


def test_scenario_binds_values_by_http_location():
    template = {
        "baseUrl": "http://127.0.0.1:18080",
        "method": "POST",
        "urlTemplate": "/tasks/{name}",
        "timeoutMs": 1000,
        "bodyType": "json",
        "scenarioStepId": "lookup",
        "scenarioBindings": [
            {"name": "text", "target": ["path", "name"], "valueType": "string"},
            {"name": "text", "target": ["query", "name"], "valueType": "string"},
            {"name": "text", "target": ["header", "x-name"], "valueType": "string"},
            {"name": "text", "target": ["body", "name"], "valueType": "string"},
            {"name": "flag", "target": ["body", "active"], "valueType": "boolean"},
        ],
    }
    _, request = build_scenario_request(template, {"text": 'a/b "c"', "flag": "false"})
    assert request["url"] == "http://127.0.0.1:18080/tasks/a%2Fb%20%22c%22"
    assert request["query"] == {"name": 'a/b "c"'}
    assert request["headers"] == {"x-name": 'a/b "c"'}
    assert request["json"] == {"name": 'a/b "c"', "active": False}
