from __future__ import annotations

import json
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from pydantic import ValidationError
from support import base_spec_dict

from testing_agent_perf_worker.compiler.compiler import compile_run_spec
from testing_agent_perf_worker.contracts.spec import RunSpec
from testing_agent_perf_worker.core.config import Settings
from testing_agent_perf_worker.core.errors import CompileError
from testing_agent_perf_worker.runner.k6 import K6Runner
from testing_agent_perf_worker.runner.workspace import Workspace


def mixed():
    payload = base_spec_dict()
    payload["specVersion"] = "1.1"
    payload["case"] = {
        "name": "mix",
        "acceptance": {"source": "missing"},
        "load": {"model": "mixed_arrival", "ratePerSecond": 5, "durationSec": 2},
        "chains": [
            {
                "scenarioId": key,
                "weightPct": pct,
                "maxVUs": 3,
                "preAllocatedVUs": 2,
                "steps": [{"name": "ping", "path": "/" + key}],
            }
            for key, pct in (("browse", 70), ("orders", 30))
        ],
    }
    return payload


def test_exact_fraction_and_chain_scope(tmp_path: Path) -> None:
    source = mixed()
    compile_run_spec(RunSpec.model_validate(source), tmp_path, tmp_path, Settings())
    plan = json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))
    scenarios = plan["options"]["scenarios"]
    assert [(v["rate"], v["timeUnit"]) for v in scenarios.values()] == [(7, "2s"), (3, "2s")]
    assert "steps" not in plan
    a, b = source["case"]["chains"]
    a["steps"][0]["extract"] = [{"name": "id", "path": "id"}]
    b["steps"][0]["path"] = "/{{var.id}}"
    with pytest.raises(CompileError):
        compile_run_spec(RunSpec.model_validate(source), tmp_path, tmp_path, Settings())


@pytest.mark.parametrize(
    "patch",
    [
        {"weightPct": 10},
        {"scenarioId": "orders"},
        {"preAllocatedVUs": 4},
        {"dataNames": ["missing"]},
    ],
)
def test_invalid_mix(patch):
    source = mixed()
    source["case"]["chains"][0].update(patch)
    with pytest.raises(ValidationError):
        RunSpec.model_validate(source)


@pytest.mark.skipif(shutil.which("k6") is None, reason="k6 not installed")
async def test_real_mixed_metrics(tmp_path: Path) -> None:
    class Target(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200 if self.path == "/browse" else 404)
            self.end_headers()

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Target) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            source = mixed()
            url = f"http://127.0.0.1:{server.server_port}"
            source["environment"]["baseUrl"] = url
            source["remoteWrite"]["url"] = url + "/write"
            settings = Settings()
            settings.k6.expected_version = ""
            workspace = Workspace.create(tmp_path / "runs", "mixed")
            compiled = compile_run_spec(
                RunSpec.model_validate(source), tmp_path, workspace.root, settings
            )
            result = await K6Runner(settings).run(compiled, workspace)
            assert result.exit_code == 0, result.log_tail
            assert result.summary
            metrics = result.summary["metrics"]
            for index, scenario in enumerate(("browse", "orders"), 1):
                selector = "{report_step:s" + str(index) + "}"
                count = metrics["mtx_started{scenario:" + scenario + "}"]["values"]["count"]
                assert metrics["http_reqs" + selector]["values"]["count"] == count
                assert metrics["http_req_failed" + selector]["values"]["passes"] == (
                    0 if index == 1 else count
                )
                assert "p(95)" in metrics["http_req_duration" + selector]["values"]
            for key, outcome in (("browse", "succeeded"), ("orders", "failed")):
                assert metrics["mtx_planned{scenario:" + key + "}"]["values"]["count"] == (
                    7 if key == "browse" else 3
                )
                count = metrics["mtx_started{scenario:" + key + "}"]["values"]["count"]
                assert 0 < count <= metrics["mtx_planned{scenario:" + key + "}"]["values"]["count"]
                assert (
                    metrics["mtx_" + outcome + "{scenario:" + key + "}"]["values"]["count"] == count
                )
        finally:
            server.shutdown()
