"""Consumer tests using claim and snapshot responses captured from control-plane c03729b5."""

import copy
import hashlib
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch

import yaml

from testing_agent_ai_worker.agent.base import AgentResult
from testing_agent_ai_worker.app.bootstrap import build_task_poller
from testing_agent_ai_worker.config.models import PiConfig, Settings
from testing_agent_ai_worker.models.execution import TaskStatus
from testing_agent_ai_worker.platform.result_sink import HttpResultSink
from testing_agent_ai_worker.platform.skills import SkillPreparer
from testing_agent_ai_worker.platform.task_source import PROTOCOL_CAPABILITIES, HttpClaimTaskSource
from testing_agent_ai_worker.skill_names import API_MATCH_SKILL
from testing_agent_ai_worker.tasks.api_case_generate.executor import ApiCaseExecutor
from testing_agent_ai_worker.tasks.api_case_generate.generation_contract import (
    validate_generated_cases_object,
)
from testing_agent_ai_worker.tasks.api_case_generate.match_context import (
    validate_matched_extraction,
)
from testing_agent_ai_worker.tasks.api_interface_match.executor import ApiInterfaceMatchExecutor

FIXTURES = Path(__file__).with_name("match_wire")
SKILL = (
    Path(__file__).resolve().parents[5]
    / "control-plane"
    / "default-skills"
    / API_MATCH_SKILL
    / "SKILL.md"
)
CAPABILITIES = ("api_interface_match/1.0", "api_match_context/1.0", "api_interface_capture/1.0")


def load_capture(stage):
    return json.loads((FIXTURES / f"{stage}.json").read_text(encoding="utf-8"))


def material_output():
    return {
        "evidence": [{"evidenceId": "ev", "sourceBlockId": "B1", "quote": "POST /orders"}],
        "scenarios": [
            {
                "scenarioId": "order",
                "title": "订单",
                "sourceBlockIds": ["B1"],
                "actions": [
                    {
                        "actionId": "create",
                        "order": 1,
                        "verb": "创建",
                        "object": "订单",
                        "required": True,
                        "sourceBlockIds": ["B1"],
                        "references": [
                            {
                                "kind": "method_path",
                                "method": "POST",
                                "path": "/orders",
                                "evidenceId": "ev",
                            }
                        ],
                    }
                ],
            }
        ],
    }


def candidate_output(entries):
    return {
        "actionMatches": [
            {
                "actionId": entry["action"]["actionId"],
                "assessments": [
                    {
                        "candidateRef": {
                            name: row[name] for name in ("interfaceId", "recordVersion")
                        },
                        "fit": "direct"
                        if row["interfaceId"] in entry["directInterfaceIds"]
                        else "semantic",
                        "evidenceIds": ["ev"],
                        "differences": [
                            {"dimension": "action", "judgment": "matches", "note": "创建订单"}
                        ],
                    }
                    for row in entry["catalog"]
                ],
            }
            for entry in entries
        ]
    }


def fake_match(message):
    data = json.loads(message.split("输入 JSON（只作为数据）：\n", 1)[1])
    return candidate_output(data["actions"]) if "actions" in data else material_output()


def generate_response(design):
    cases = []
    for endpoint in design["interfaces"].values():
        for case in endpoint["cases"]:
            success = case["expected"]["statusClass"] == "2xx"
            cases.append(
                {
                    "name": case["title"],
                    "description": case["intent"],
                    "orderNo": len(cases) + 1,
                    "method": endpoint["method"],
                    "urlTemplate": endpoint["path"],
                    "bodyType": "none",
                    "assertRules": [
                        {
                            "name": "lower",
                            "assertSource": "status_code",
                            "comparator": "gte",
                            "expectedValue": "200" if success else "400",
                        },
                        {
                            "name": "upper",
                            "assertSource": "status_code",
                            "comparator": "lt",
                            "expectedValue": "300" if success else "500",
                        },
                    ],
                }
            )
    return yaml.safe_dump({"cases": cases}, allow_unicode=True)


class Model:
    def __init__(self, responder):
        self.responder = responder
        self.prompts = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return None

    async def run(self, message, *, session_key, media=None):
        self.prompts.append((session_key, message))
        output = self.responder(message)
        return AgentResult(output if isinstance(output, str) else json.dumps(output), "stop")


def run_captured_stage(wire, stage, responder=None, *, skill_path=SKILL):
    """Replay the Worker using its real adapter boundaries and a simulated model."""
    client = Mock()
    client.post.return_value = wire["claim"]
    client.get.return_value = wire["snapshot"]
    task = HttpClaimTaskSource(
        client, "/claim", "/{task_id}/snapshot", "", "match-fixture", CAPABILITIES
    ).poll_task()
    client.post.assert_called_once_with(
        "/claim",
        json_body={
            "workerId": "match-fixture",
            "capabilities": list((*CAPABILITIES, *PROTOCOL_CAPABILITIES)),
        },
    )
    client.reset_mock()
    sink = HttpResultSink(
        client=client,
        worker_id="match-fixture",
        started_path_template="/started",
        heartbeat_path_template="/heartbeat",
        progress_path_template="/progress",
        completed_path_template="/completed",
    )

    def default_responder(message):
        if stage == "match":
            return fake_match(message)
        if stage == "interface_extract":
            key = task.payload.interfaces[0]["interfaceKey"]
            return {key: {"method": "POST", "path": "/orders"}}
        if stage == "api_design":
            captured_generate = json.loads(load_capture("generate")["snapshot"]["configJson"])
            return {
                field: captured_generate[field] for field in ("apiDesign", "apiMatchDesignCoverage")
            }
        return generate_response(json.loads(task.config_json)["apiDesign"])

    model = Model(responder or default_responder)
    factory = Mock(return_value=model)
    with tempfile.TemporaryDirectory() as directory:
        config = PiConfig(runtime_root=directory)
        if stage == "match":
            skill = skill_path.read_bytes()
            client.get.return_value = {
                "files": [
                    {
                        "fileId": "skill-file",
                        "path": "SKILL.md",
                        "size": len(skill),
                        "sha256": hashlib.sha256(skill).hexdigest(),
                    }
                ]
            }
            client.get_signed_file_bytes.return_value = skill
            SkillPreparer(client, config, "match-fixture")(task)
            executor = ApiInterfaceMatchExecutor(agent_config=config, agent_factory=factory)
        else:
            executor = ApiCaseExecutor(agent_config=config)
        with patch("testing_agent_ai_worker.tasks.api_case_generate.chain.create_agent", factory):
            result = executor.execute(task, datetime.now(UTC), sink.submit_progress)
        if result is not None:
            assert result.status is TaskStatus.SUCCESS
            sink.submit_result(result)
        if stage == "match":
            assert factory.call_args.kwargs["tools"] == ()
    return task, model, client


class CapturedMatchContractTests(unittest.TestCase):
    def test_confirmed_raw_body_passes_each_stage_without_body_patches(self):
        generate_wire = load_capture("generate")
        generate_config = json.loads(generate_wire["snapshot"]["configJson"])
        key = generate_wire["snapshot"]["run"]["interfaces"][0]["interfaceKey"]
        body = "line one\nline two\n"
        definition = {"bodyType": "raw", "bodyText": body}
        extraction = {key: {"method": "POST", "path": "/orders", "data": body}}
        extract_wire = load_capture("interface_extract")
        extract_wire["snapshot"]["run"]["interfaces"][0].update(definition)
        _, _, transport = run_captured_stage(
            extract_wire, "interface_extract", lambda _: extraction
        )
        self.assertEqual(
            json.loads(transport.patch.call_args.kwargs["json_body"]["configJson"]),
            {
                "apiExtraction": extraction,
            },
        )

        design_wire = load_capture("api_design")
        design_wire["snapshot"]["run"]["interfaces"][0].update(definition)
        design_wire["snapshot"]["configJson"] = json.dumps({"apiExtraction": extraction})
        _, model, transport = run_captured_stage(design_wire, "api_design")
        self.assertIn("不可拆分的 raw 正文", model.prompts[0][1])
        approved = transport.patch.call_args.kwargs["json_body"]
        generate_config.update(json.loads(approved["configJson"]))
        generate_config.update(json.loads(approved["resultSummaryJson"]))
        generate_wire["snapshot"]["run"]["interfaces"][0].update(definition)
        generate_wire["snapshot"]["configJson"] = json.dumps(generate_config)
        rows = yaml.safe_load(generate_response(generate_config["apiDesign"]))
        rows["cases"][0].update(definition)
        _, _, transport = run_captured_stage(
            generate_wire, "generate", lambda _: yaml.safe_dump(rows)
        )
        result = transport.post.call_args.kwargs["json_body"]
        self.assertEqual(yaml.safe_load(result["resultYaml"])["cases"][0]["bodyText"], body)
        rows["cases"][0]["bodyText"] = body.rstrip()
        with self.assertRaisesRegex(ValueError, "原始请求体与冻结提取不一致"):
            run_captured_stage(generate_wire, "generate", lambda _: yaml.safe_dump(rows))

    def test_nested_array_patch_and_frozen_request_requirements(self):
        wire = load_capture("generate")["snapshot"]
        frozen = json.loads(wire["configJson"])
        interface = wire["run"]["interfaces"][0]
        key = interface["interfaceKey"]
        interface.update(bodyType="json", bodySchema={"required": ["items"]})
        extraction = frozen["apiExtraction"]
        extraction[key]["json"] = {
            "items": [{"value": "optional identifier"}, {"value": "required identifier"}],
        }
        design = frozen["apiDesign"]
        case = design["interfaces"][key]["cases"][0]
        case["patch"] = {"json": [{"op": "remove", "path": "/items/0"}]}
        yaml_cases = yaml.safe_load(generate_response(design))
        row = yaml_cases["cases"][0]
        row.update(bodyType="json", bodyJson={"items": [{"value": "kept"}]})
        validate_matched_extraction(extraction, [interface])
        validate_generated_cases_object(
            yaml_cases, extraction, design, definitions={key: interface}
        )
        row["bodyJson"]["items"].append({"value": "unexpected"})
        with self.assertRaisesRegex(ValueError, "数组长度"):
            validate_generated_cases_object(
                yaml_cases, extraction, design, definitions={key: interface}
            )
        row["bodyJson"] = {}
        with self.assertRaisesRegex(ValueError, "缺少必传字段"):
            validate_generated_cases_object(
                yaml_cases, extraction, design, definitions={key: interface}
            )

    def test_new_capabilities_are_opt_in_for_older_control_plane(self):
        settings = Settings(
            worker={"worker_id": "match-fixture"}, platform={"base_url": "http://fixture"}
        )
        for value, expected in (("", ()), ("1", CAPABILITIES)):
            with (
                self.subTest(value=value),
                patch.dict("os.environ", {"TESTING_AGENT_API_MATCH_CAPABILITIES": value}),
            ):
                source = build_task_poller(settings).task_source
                source.client = Mock()
                source.client.post.return_value = None
                source.poll_task()
                body = source.client.post.call_args.kwargs["json_body"]
                self.assertEqual(body["capabilities"], list((*expected, *PROTOCOL_CAPABILITIES)))

    def test_match_returns_skill_digest_and_verified_evidence(self):
        with self.assertLogs("testing_agent_ai_worker", "INFO") as logs:
            task, model, client = run_captured_stage(load_capture("match"), "match")
        candidate_calls = [
            record.getMessage()
            for record in logs.records
            if record.getMessage().startswith("api_interface_match_call ")
            and "phase=candidate_analysis" in record.getMessage()
        ]
        self.assertEqual(len(candidate_calls), 2)
        for status, message in zip(("started", "completed"), candidate_calls, strict=True):
            self.assertIn(
                f"task_id={task.task_id} attempt_id={task.attempt_id} phase=candidate_analysis "
                f"status={status} batch_index=1 batch_count=1",
                message,
            )
        client.patch.assert_not_called()
        request = client.post.call_args.kwargs["json_body"]
        self.assertEqual(request["attemptId"], task.attempt_id)
        output = json.loads(request["configJson"])["apiInterfaceMatch"]
        self.assertEqual(output["schemaVersion"], "api_interface_match_result/1.0")
        self.assertNotIn("matchMode", output)
        self.assertEqual(output["skillRevision"], hashlib.sha256(SKILL.read_bytes()).hexdigest())
        self.assertEqual(output["evidence"][0]["locator"], "第1段")
        self.assertEqual(output["actionMatches"][0]["assessments"][0]["fit"], "direct")
        self.assertNotIn("preselectedRef", output["actionMatches"][0])
        self.assertNotIn("matchStatus", output["actionMatches"][0])
        self.assertEqual(len({key for key, _ in model.prompts}), 2)
        self.assertIn("/skills/mtx-match-api-interfaces?", client.get.call_args.args[0])

    def test_old_and_transition_snapshots_keep_required_scene_actions_and_old_wire(self):
        material = material_output()
        scenario = material["scenarios"][0]
        original = scenario["actions"][0]
        scenario["actions"].append({**original, "actionId": "verify", "order": 2, "verb": "验证"})
        scenario["dependencies"] = [
            {
                "fromActionId": "create",
                "toActionId": "verify",
                "kind": "sequence",
                "sourceBlockIds": ["B1"],
            }
        ]

        def respond(message):
            data = json.loads(message.split("输入 JSON（只作为数据）：\n", 1)[1])
            return candidate_output(data["actions"]) if "actions" in data else material

        for transition in (False, True):
            with self.subTest(transition=transition):
                wire = load_capture("match")
                if transition:
                    wire["snapshot"]["run"]["apiMatchInput"]["matchMode"] = "interface_capture"
                _, _, client = run_captured_stage(wire, "match", respond)
                output = json.loads(client.post.call_args.kwargs["json_body"]["configJson"])[
                    "apiInterfaceMatch"
                ]
                self.assertNotIn("matchMode", output)
                scene = output["scenarios"][0]
                self.assertEqual(scene["dependencies"], scenario["dependencies"])
                self.assertEqual(
                    [row["actionId"] for row in scene["actions"]], ["create", "verify"]
                )
                self.assertTrue(all(row["required"] for row in scene["actions"]))
                self.assertIn("/skills/mtx-match-api-interfaces?", client.get.call_args.args[0])

    def test_three_stages_preserve_frozen_inputs_and_single_request_yaml(self):
        for stage in ("interface_extract", "api_design", "generate"):
            with self.subTest(stage=stage):
                wire = load_capture(stage)
                task, model, client = run_captured_stage(wire, stage)
                key = task.payload.interfaces[0]["interfaceKey"]
                self.assertEqual(key, "if_" + "orders-create".encode().hex())
                self.assertIn(key, model.prompts[0][1])
                if stage == "generate":
                    request = client.post.call_args.kwargs["json_body"]
                    source = json.loads(request["resultSummaryJson"])["apiMatchCaseSources"]
                    self.assertEqual(
                        source["cases"][0],
                        {
                            "designCaseId": "create-design",
                            "interfaceKey": key,
                            "caseOrderNo": 1,
                            "actionIds": ["create"],
                            "constraintIds": [],
                            "interfaceId": "orders-create",
                            "recordVersion": 1,
                        },
                    )
                    frozen = json.loads(wire["snapshot"]["configJson"])
                    self.assertEqual(
                        json.loads(request["configJson"]),
                        {
                            "apiDesign": frozen["apiDesign"],
                            "apiExtraction": frozen["apiExtraction"],
                        },
                    )
                    self.assertEqual(
                        yaml.safe_load(request["resultYaml"])["cases"][0]["extractRules"], []
                    )
                else:
                    request = client.patch.call_args.kwargs["json_body"]
                    self.assertEqual(request["stageStatus"], "waiting_review")
                    if stage == "api_design":
                        sidecar = json.loads(request["resultSummaryJson"])["apiMatchDesignCoverage"]
                        self.assertEqual(sidecar["cases"][0]["actionIds"], ["create"])

    def test_bad_extraction_and_future_context_cannot_enter_the_chain(self):
        wire = load_capture("interface_extract")
        with self.assertRaisesRegex(ValueError, "冻结定义一致"):
            run_captured_stage(
                wire,
                "interface_extract",
                lambda _: {"other": {"method": "POST", "path": "/orders"}},
            )
        wire["snapshot"]["run"]["apiMatchContext"]["schemaVersion"] = "api_match_context/2.0"
        with self.assertRaisesRegex(ValueError, "快照版本"):
            run_captured_stage(wire, "interface_extract")

    def test_design_retry_reuses_extraction_and_reports_uncovered_constraints(self):
        wire = load_capture("api_design")
        context = wire["snapshot"]["run"]["apiMatchContext"]
        action = context["scenarios"][0]["actions"][0]
        action["preconditions"] = [
            {
                "constraintId": "fixture",
                "text": "已有订单",
                "basisStatus": "explicit",
                "sourceBlockIds": ["B1"],
            }
        ]
        other = {**copy.deepcopy(action), "actionId": "inspect", "order": 2, "preconditions": []}
        context["scenarios"][0]["actions"].append(other)
        identity = next(iter(context["interfaces"].values()))
        identity["actionIds"].append("inspect")
        context["coverageGaps"] = [
            {
                "code": "sequence_not_executed",
                "scenarioId": "order",
                "actionId": "inspect",
                "detail": "创建后才能查看",
            }
        ]
        with self.assertRaisesRegex(ValueError, "设计和覆盖"):
            run_captured_stage(wire, "api_design", lambda _: {})
        for payload in (wire["claim"], wire["snapshot"]["run"]):
            payload["attemptId"] = "retry-design-attempt"
        model_output = json.loads(load_capture("generate")["snapshot"]["configJson"])
        model_output.pop("apiExtraction")
        model_output["apiMatchDesignCoverage"]["cases"][0]["constraintIds"] = ["fixture"]
        _, model, client = run_captured_stage(wire, "api_design", lambda _: model_output)
        self.assertIn("sequence_not_executed", model.prompts[0][1])
        request = client.patch.call_args.kwargs["json_body"]
        self.assertEqual(request["attemptId"], "retry-design-attempt")
        self.assertEqual(
            json.loads(request["configJson"])["apiExtraction"],
            json.loads(wire["snapshot"]["configJson"])["apiExtraction"],
        )
        summary = json.loads(request["resultSummaryJson"])["apiMatchDesignCoverage"]
        self.assertEqual(summary["cases"][0]["constraintIds"], [])
        self.assertEqual(
            {row["code"] for row in summary["coverageGaps"]},
            {
                "action_not_covered",
                "constraint_not_covered",
            },
        )

        generation = load_capture("generate")
        generation["snapshot"]["run"]["apiMatchContext"] = context
        config = {
            **json.loads(request["configJson"]),
            "apiMatchDesignCoverage": summary,
        }
        generation["snapshot"]["configJson"] = json.dumps(config)
        _, _, client = run_captured_stage(generation, "generate")
        result = json.loads(client.post.call_args.kwargs["json_body"]["resultSummaryJson"])
        self.assertEqual(result["apiMatchCrossRequestGaps"], context["coverageGaps"])
        self.assertEqual(result["apiMatchCoverageGaps"], summary["coverageGaps"])
        summary["cases"][0]["actionIds"].append("inspect")
        generation["snapshot"]["configJson"] = json.dumps(config)
        _, _, client = run_captured_stage(generation, "generate")
        result = json.loads(client.post.call_args.kwargs["json_body"]["resultSummaryJson"])
        self.assertEqual(
            result["apiMatchCaseSources"]["cases"][0]["actionIds"], ["create", "inspect"]
        )
        self.assertEqual(result["apiMatchCrossRequestGaps"], context["coverageGaps"])
        summary["cases"][0]["constraintIds"] = ["fixture"]
        generation["snapshot"]["configJson"] = json.dumps(config)
        with self.assertRaisesRegex(ValueError, "重新生成并审核设计"):
            run_captured_stage(generation, "generate")
