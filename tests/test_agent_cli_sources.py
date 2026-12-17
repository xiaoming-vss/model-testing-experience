"""Compare approved query bindings with browser and Agent OpenAPI without network access."""

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "docs/records/2026-12-15-agent-cli-operations.json"
CONTROL = ROOT / "apps/control-plane"
SOURCES = {
    "auth.whoami": "/user",
    "project.list": "/projects",
    "sprint.list": "/projects/{projectId}/sprints",
    "requirement.list": "/sprints/{sprintId}/requirements",
    "requirement.get": "/requirements/{requirementId}",
    "case.list": "/projects/{projectId}/function-test-cases",
    "case.get": "/function-test-cases/{caseId}",
}


GRAPH = "/v1/agent/requirements/{requirementId}/generation"
STAGE = GRAPH + "/{kind}/stages/{stage}"
RUN = "/v1/agent/generation/runs/{attemptId}"
EXTERNAL = GRAPH + "/function/stages/{stage}/external"
REVIEW = (
    GRAPH
    + "/function/stages/{stage}/candidates/{candidateId}/snapshots/{snapshotId}/review"
)
WRITES = {
    "sprint.preview": ("/v1/agent/projects/{projectId}/sprints/preview","sprint:create"),
    "sprint.create": ("/v1/agent/projects/{projectId}/sprints","sprint:create"),
    "requirement.preview": ("/v1/agent/sprints/{sprintId}/requirements/preview","requirement:create"),
    "requirement.create": ("/v1/agent/sprints/{sprintId}/requirements","requirement:create"),
    "review.record": (REVIEW, "generation:self-check"),
    "review.submit": (REVIEW + "/revision", "generation:self-check"),
    "external.submit": (EXTERNAL, "generation:external"),
    "generation.run": (STAGE + "/runs", "generation:run"),
    "generation.cancel": (RUN + "/cancel", "generation:cancel"),
}
GRAPH_READS = {
    "generation.plan": (GRAPH + "/plans/{goal}", "generation:read"),
    "review.get": (REVIEW, "generation:self-check"),
    "review.prepare": (REVIEW + "/revision", "generation:self-check"),
    "external.prepare": (EXTERNAL, "generation:external"),
    "generation.models": (
        "/v1/agent/projects/{projectId}/generation/models",
        "generation:run",
    ),
    "generation.progress": (RUN, "generation:read"),
    "generation.wait": (RUN, "generation:read"),
    "generation.graph": (GRAPH, "generation:read"),
    "generation.status": (STAGE, "generation:read"),
    "candidate.list": (STAGE + "/candidates", "generation:read"),
    "candidate.get": (STAGE + "/candidates/{candidateId}", "candidate:read"),
}


class AgentCliSources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
        frozen = ROOT / "apps/cli/internal/catalog/contract.json"
        cls.commands = json.loads(frozen.read_text(encoding="utf-8"))["commands"]
        result = subprocess.run(
            [
                str(CONTROL / ".venv/bin/python"),
                "-c",
                "import json,sys; sys.path.insert(0,'src'); "
                "from testing_agent.app import app; print(json.dumps(app.openapi()))",
            ],
            cwd=CONTROL,
            stdout=subprocess.PIPE,
            check=True,
            timeout=90,
        )
        cls.api = json.loads(result.stdout)

    def resolve(self, schema):
        if "$ref" in schema:
            return self.api["components"]["schemas"][schema["$ref"].split("/")[-1]]
        return schema

    def test_inventory(self):
        self.assertEqual(self.catalog["agentPrefix"], "/v1/agent")
        self.assertEqual(self.catalog["method"], "GET")
        ops = self.catalog["operations"]
        self.assertEqual(
            set(self.commands), set(SOURCES) | set(GRAPH_READS) | set(WRITES)
        )
        for name, (path, scope) in (GRAPH_READS | WRITES).items():
            cmd = self.commands[name]
            self.assertEqual(
                (cmd["path"], cmd["scope"], cmd["method"], cmd["available"]),
                (path, scope, "POST" if name in WRITES else "GET", True),
            )
        self.assertEqual(len(ops), len(SOURCES))
        self.assertEqual({op["name"]: op["path"] for op in ops}, SOURCES)
        for op in ops:
            with self.subTest(command=op["name"]):
                cmd = self.commands[op["name"]]
                self.assertEqual(cmd["path"], "/v1/agent" + op["path"])
                self.assertEqual(cmd["method"], "GET")
                self.assertEqual(cmd["scope"], op["scope"])
                self.assertTrue(cmd["available"])
                domain = op["name"].split(".")[0]
                self.assertEqual(
                    op["scope"], ("self" if domain == "auth" else domain) + ":read"
                )

    def test_bindings(self):
        for op in self.catalog["operations"]:
            with self.subTest(command=op["name"]):
                spec = self.api["paths"]["/v1" + op["path"]]["get"]
                params = {
                    p["name"]: p
                    for p in spec.get("parameters", [])
                    if p["in"] in ("path", "query")
                }
                cmd = self.commands[op["name"]]
                mappings = cmd["parameters"]
                self.assertEqual(
                    {flag: p["name"] for flag, p in mappings.items()}, op["args"]
                )
                for flag, param in mappings.items():
                    source = params[param["name"]]
                    self.assertEqual(param["in"], source["in"])
                    self.assertEqual(
                        cmd["request"]["properties"][flag], param["schema"]
                    )
                    self.assertEqual(
                        flag in cmd["request"]["required"],
                        source.get("required", False),
                    )
                    if "type" in source["schema"]:
                        self.assertEqual(
                            param["schema"]["type"], source["schema"]["type"]
                        )
                    if "maximum" in source["schema"]:
                        self.assertEqual(
                            param["schema"]["maximum"], source["schema"]["maximum"]
                        )
                args = set(op["args"].values())
                self.assertEqual(len(args), len(op["args"]))
                self.assertLessEqual(args, set(params))
                self.assertLessEqual(
                    {k for k, p in params.items() if p.get("required")}, args
                )
                if "pageSize" in args:
                    self.assertEqual(
                        params["pageSize"]["schema"]["maximum"], op["pageMax"]
                    )
                for name in args:
                    if name.endswith("Id"):
                        self.assertEqual(params[name]["schema"]["type"], "string")

    def test_response_projection(self):
        for op in self.catalog["operations"]:
            with self.subTest(command=op["name"]):
                spec = self.api["paths"]["/v1" + op["path"]]["get"]
                body = spec["responses"]["200"]["content"]["application/json"]["schema"]
                fields = self.resolve(self.resolve(body)["properties"]["data"])[
                    "properties"
                ]
                if op["name"].endswith(".list"):
                    self.assertIn("total", fields)
                    fields = self.resolve(fields["items"]["items"])["properties"]
                dto = self.commands[op["name"]]["response"]["properties"]["data"]
                if op["name"].endswith(".list"):
                    dto = dto["properties"]["items"]["items"]
                projection = set(op["fields"])
                self.assertEqual(set(dto["properties"]), projection)
                for key in projection:
                    source = self.resolve(fields[key])
                    if "enum" in source:
                        self.assertEqual(dto["properties"][key]["enum"], source["enum"])
                    elif "type" in source:
                        self.assertEqual(dto["properties"][key]["type"], source["type"])
                    else:
                        self.assertEqual(
                            set(dto["properties"][key]["type"]),
                            {t["type"] for t in source["anyOf"]},
                        )
                self.assertTrue(projection)
                self.assertEqual(len(projection), len(op["fields"]))
                self.assertLessEqual(projection, set(fields))
                self.assertFalse(
                    projection
                    & {"email", "documentDownloadUrl", "permissions", "isSuperAdmin"}
                )

    def test_live_agent_targets(self):
        targets = {
            (p, method.upper())
            for p, item in self.api["paths"].items()
            for method in item
            if p.startswith("/v1/agent/") and p != "/v1/agent/session/revoke"
        }
        self.assertEqual(
            targets, {(cmd["path"], cmd["method"]) for cmd in self.commands.values()}
        )
        for name, cmd in self.commands.items():
            with self.subTest(name=name):
                spec = self.api["paths"][cmd["path"]][cmd["method"].lower()]
                if name in WRITES:
                    body = self.resolve(
                        spec["requestBody"]["content"]["application/json"]["schema"]
                    )
                    bindings = {
                        v["name"]: k
                        for k, v in cmd["parameters"].items()
                        if v["in"] == "body"
                    }
                    self.assertEqual(set(body["properties"]), set(bindings))
                    self.assertFalse(body["additionalProperties"])
                    self.assertEqual(
                        set(body.get("required", [])),
                        {
                            k
                            for k, v in bindings.items()
                            if v in cmd["request"]["required"]
                        },
                    )
                params = spec["parameters"]
                headers = [p["name"].lower() for p in params if p["in"] == "header"]
                self.assertEqual(headers, ["authorization"])
                self.assertEqual(
                    {(p["name"], p["in"]) for p in params if p["in"] != "header"},
                    {
                        (p["name"], p["in"])
                        for p in cmd["parameters"].values()
                        if p["in"] in ("path", "query")
                    },
                )
                for p in params:
                    if p["in"] == "header":
                        continue
                    flag, binding = next(
                        (k, v)
                        for k, v in cmd["parameters"].items()
                        if v["name"] == p["name"]
                    )
                    self.assertEqual(p["required"], flag in cmd["request"]["required"])
                    actual = p["schema"]
                    if "anyOf" in actual:
                        actual = next(t for t in actual["anyOf"] if t["type"] != "null")
                    for key in ("type", "minimum", "maximum"):
                        self.assertEqual(actual.get(key), binding["schema"].get(key))
                content = spec["responses"]["200"]["content"]["application/json"][
                    "schema"
                ]
                actual = self.resolve(self.resolve(content)["properties"]["data"])
                expected = cmd["response"]["properties"]["data"]
                self.check_shape(actual, expected)

    def check_shape(self, actual, expected):
        actual = self.resolve(actual)
        if "enum" in expected:
            self.assertEqual(actual["enum"], expected["enum"])
        elif "anyOf" in actual:
            self.assertEqual(
                {t["type"] for t in actual["anyOf"]}, set(expected["type"])
            )
        elif actual["type"] == "object":
            self.assertEqual(set(actual["properties"]), set(expected["properties"]))
            for key, child in actual["properties"].items():
                self.check_shape(child, expected["properties"][key])
        elif actual["type"] == "array":
            self.assertEqual(expected["type"], "array")
            self.check_shape(actual["items"], expected["items"])
        else:
            self.assertEqual(actual["type"], expected["type"])
