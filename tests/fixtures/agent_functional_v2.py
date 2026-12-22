"""Exercise the compiled client with FastAPI, a temporary SQLite project and synthetic PAT."""

import json
import os
import subprocess
import threading
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

from test_generation_candidate_workflow_e2e_api import (
    adopt,
    api as api,
    complete,
    imported_case_count,
    launch,
    material_artifact,
    points_artifact,
    read,
    scope_artifact,
    workflow as workflow,
)


def samples():
    return {
        "requirement_analysis": scope_artifact(),
        "case_names": points_artifact(),
        "detailed_cases": {
            "cases": [
                dict(
                    case_id="T1",
                    case_module="保存",
                    case_title="保存后展示结果",
                    case_type="功能测试",
                    priority="2",
                    precondition=[],
                    test_steps=["保存"],
                    expected_results=["展示结果"],
                    sourcePoints=[dict(stage="case_names", pointId="tp-1")],
                )
            ],
            "assertionEvidence": [
                dict(
                    assertionId="tp-1.a1",
                    pointId="tp-1",
                    check="展示结果",
                    materialBlockIds=["B1"],
                    status="mapped",
                    evidence=[
                        dict(caseId="T1", step=1, action="保存", expected="展示结果")
                    ],
                )
            ],
        },
    }


def test_functional_v2(workflow, tmp_path):
    w = workflow
    w.api.app.state.settings = replace(
        w.api.app.state.settings, agent_origin="https://studio.test"
    )
    req, run = launch(w, "requirement_analysis", "extracting_text")
    material = complete(
        w, "requirement_analysis", "extracting_text", req, run, material_artifact()
    )
    adopt(w, material, "requirement_analysis", "extracting_text")
    ops = [
        "generation:read",
        "requirement:read",
        "candidate:read",
        "case:read",
        "generation:external",
    ]
    body = dict(
        name="fixture",
        pairs=[dict(projectId=w.pid, operation=a) for a in ops],
        expiresAt=(datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    )
    token = w.api.post("/v1/agent-hub/pats", headers=w.headers, json=body).json()[
        "data"
    ]["pat"]
    calls = []

    class Relay(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get(
                "Authorization"
            ) != "Bearer " + token or not self.path.startswith("/v1/agent/"):
                return self.send_error(403)
            calls.append(self.command)
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            res = w.api.request(
                self.command,
                self.path,
                content=raw,
                headers={
                    "Authorization": "Bearer " + token,
                    "Content-Type": "application/json",
                },
            )
            self.send_response(res.status_code)
            self.end_headers()
            self.wfile.write(res.content)

        do_POST = do_GET

    def cli(*args, expected=0):
        p = subprocess.run(
            [
                os.environ["MTX_TEST_BINARY"],
                *args,
                "--site",
                site,
                "--pat-stdin",
                "--requirement",
                w.rid,
            ],
            env=dict(os.environ, HOME=str(tmp_path), XDG_CONFIG_HOME=str(tmp_path)),
            input=token.encode(),
            capture_output=True,
            timeout=40,
        )
        result = json.loads(p.stdout)
        assert p.returncode == expected, (args[:2], result["message"])
        return result["data"]

    with HTTPServer(("127.0.0.1", 0), Relay) as server:
        site = f"http://127.0.0.1:{server.server_port}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for stage, artifact in samples().items():
                assert (
                    cli("generation", "plan", "--goal", "detailed_cases")["nextStage"]
                    == stage
                )
                packet = cli("external", "prepare", "--stage", stage)
                path = tmp_path / "input.json"
                flags = (
                    "--stage",
                    stage,
                    "--file",
                    str(path),
                    "--attempt",
                    packet["attemptId"],
                )
                bad = deepcopy(artifact)
                if stage == "case_names":
                    bad["testPoints"][0]["assertions"][0]["materialBlockIds"] = [
                        "missing"
                    ]
                elif stage == "detailed_cases":
                    bad["assertionEvidence"][0]["evidence"][0]["step"] = 999999
                else:
                    bad["nonTestableBlocks"].append(
                        dict(blockId="missing", reason="missing")
                    )
                path.write_text(json.dumps(bad))
                before = len(calls)
                for command in ("validate", "submit"):
                    assert cli("external", command, *flags, expected=2)["sent"] is False
                path.write_text(json.dumps(artifact))
                report = cli("external", "validate", *flags)
                assert not report["sent"] and "warning" not in report
                assert len(calls) == before
                receipt = cli("external", "submit", *flags)
                assert not receipt["replayed"]
                assert cli("external", "submit", *flags) == dict(receipt, replayed=True)
                candidate = cli(
                    "candidate",
                    "get",
                    "--kind",
                    "function",
                    "--stage",
                    stage,
                    "--candidate",
                    receipt["candidateId"],
                )
                assert (
                    candidate["snapshotId"]
                    and candidate["candidateId"] == receipt["candidateId"]
                    and not candidate["isCurrent"]
                )
                listing = read(
                    w, w.bases["function"] + "/stages/" + stage + "/candidates"
                )
                assert listing["total"] == 1
                if stage != "detailed_cases":
                    adopt(w, listing["items"][0], "function", stage)
                print("verified", stage, flush=True)
            assert imported_case_count(w) == 0
        finally:
            server.shutdown()
            thread.join()
