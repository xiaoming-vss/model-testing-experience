import json
import tempfile
import unittest
from copy import deepcopy
from unittest.mock import patch

import yaml

from testing_agent_ai_worker.tasks.api_case_generate.chain import run_api_stage
from testing_agent_ai_worker.tasks.api_case_generate.design_contract import (
    DESIGN_SCHEMA_VERSION,
    DesignValidationError,
    validate_design_object,
)
from tests.unit.tasks.api_case_generate.test_design_contract import (
    missing_case,
    positive_case,
    tasks_detail,
    yaml_case,
)

NAMES = ["read_alpha", "read_beta", "read_gamma", "read_delta", "read_epsilon", "read_zeta"]


def extraction(names: list[str]) -> dict:
    return {
        name: {
            "path": f"/api/{name}",
            "method": "GET",
            "query": {"q": "string (必传) # 查询关键字"},
            "response": {"id": "string # [关键提取]"},
        }
        for name in names
    }


def design_for(names: list[str]) -> dict:
    return {
        "schemaVersion": DESIGN_SCHEMA_VERSION,
        "interfaces": {
            name: {
                "method": "GET",
                "path": f"/api/{name}",
                "cases": [
                    {
                        "id": f"{name}_positive_full",
                        "title": f"{name}-正向-全参数",
                        "category": "positive",
                        "priority": "P0",
                        "intent": "验证完整参数查询成功",
                        "basis": {
                            "kind": "positive",
                            "section": "",
                            "field": "",
                            "constraint": "",
                        },
                        "patch": {},
                        "expected": {
                            "statusClass": "2xx",
                            "assertions": [
                                {
                                    "assertSource": "body_jsonpath",
                                    "targetExpr": "$.id",
                                    "comparator": "exists",
                                    "expectedValue": "",
                                }
                            ],
                        },
                    },
                    {
                        "id": f"{name}_missing_query",
                        "title": f"{name}-反向-缺少查询参数",
                        "category": "negative",
                        "priority": "P1",
                        "intent": "验证缺少必填查询参数时请求被拒绝",
                        "basis": {
                            "kind": "required",
                            "section": "query",
                            "field": "/q",
                            "constraint": "required",
                        },
                        "patch": {"query": [{"op": "remove", "path": "/q"}]},
                        "expected": {"statusClass": "4xx", "assertions": []},
                    },
                ],
                "uncovered": [],
            }
            for name in names
        },
    }


def prompt_payload(message: str) -> dict:
    payload, _ = json.JSONDecoder().raw_decode(message[message.index("{") :])
    return payload


def yaml_for(payload: dict) -> str:
    cases = []
    start = payload["batch"]["startOrderNo"]
    for offset, (name, interface) in enumerate(payload["apiDesign"]["interfaces"].items()):
        for inner, case in enumerate(interface["cases"]):
            order = start + offset * len(interface["cases"]) + inner
            status = case["expected"]["statusClass"]
            query = {"q": "value"}
            for op in case.get("patch", {}).get("query", []):
                if op["op"] == "remove" and op["path"] == "/q":
                    query.pop("q", None)
            rules = [
                {
                    "name": "状态码下界",
                    "orderNo": 1,
                    "assertSource": "status_code",
                    "targetExpr": "",
                    "comparator": "gte",
                    "expectedValue": "200" if status == "2xx" else "400",
                },
                {
                    "name": "状态码上界",
                    "orderNo": 2,
                    "assertSource": "status_code",
                    "targetExpr": "",
                    "comparator": "lt",
                    "expectedValue": "300" if status == "2xx" else "500",
                },
            ]
            for index, assertion in enumerate(case["expected"]["assertions"], start=3):
                rules.append(
                    {
                        "name": f"业务断言{index}",
                        "orderNo": index,
                        **assertion,
                    }
                )
            cases.append(
                {
                    "name": case["title"],
                    "description": case["intent"],
                    "enabled": True,
                    "orderNo": order,
                    "method": "GET",
                    "urlTemplate": f"/api/{name}",
                    "headers": {},
                    "query": query,
                    "bodyType": "none",
                    "bodyText": "",
                    "timeoutMs": 5000,
                    "continueOnFailure": False,
                    "extractRules": [],
                    "assertRules": rules,
                }
            )
    return yaml.safe_dump({"cases": cases}, allow_unicode=True, sort_keys=False)


class _Result:
    def __init__(self, content: str) -> None:
        self.content = content


class _Bot:
    def __init__(self, responder) -> None:
        self.responder = responder
        self.calls: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return None

    async def run(self, message: str, session_key: str, **kwargs) -> _Result:
        self.calls.append(message)
        return _Result(self.responder(message))


class _Factory:
    def __init__(self, responder) -> None:
        self.bot = _Bot(responder)

    def __call__(self, **kwargs):
        return self.bot


class ApiStageBatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_design_repairs_invalid_and_missing_coverage_in_one_round(self) -> None:
        name, capped = "probe", "capped"
        baseline = extraction([name, capped])
        baseline[name]["json"] = {"deviceCode": "string (必传)", "note": "string (可选)"}
        baseline[capped]["json"] = {
            field: "integer (必传)" for field in ("dataId", "progress", "deviceCode")
        }
        good = design_for([name, capped])
        cases = good["interfaces"][name]["cases"]
        cases.append(missing_case(name, "json", "deviceCode"))
        cases.append(
            positive_case(
                "minimum", "最小参数正向", patch={"json": [{"op": "remove", "path": "/note"}]}
            )
        )
        good["interfaces"][capped]["uncovered"] = [
            {
                "kind": "required",
                "section": "json",
                "field": f"/{field}",
                "constraint": "required",
                "reason": "soft_cap",
            }
            for field in ("dataId", "progress", "deviceCode")
        ]
        bad = deepcopy(good)
        bad_cases = bad["interfaces"][name]["cases"]
        bad_cases[0]["intent"] = 7
        bad_cases[1]["intent"] = 7
        del bad_cases[2:]
        uncovered = bad["interfaces"][capped]["uncovered"]
        uncovered[1]["reason"] = []
        uncovered.pop()

        def respond(message: str) -> str:
            if "【校验问题】" not in message:
                return json.dumps(bad)
            feedback = message.rsplit("【校验问题】\n", 1)[1]
            for issue in (
                "interfaces.probe.cases[0].intent",
                "interfaces.probe.cases[1].intent",
                "interfaces.probe: 存在可选字段",
                "interfaces.probe: 缺少必填缺失用例：json/deviceCode",
                "interfaces.capped.uncovered[1].reason",
                "interfaces.capped: 超出上限的必填约束必须写入 uncovered，缺少：json/deviceCode",
            ):
                self.assertIn(issue, feedback)
            self.assertNotIn("缺少必填缺失用例：query/q", feedback)
            self.assertNotIn('"field":"/progress"', feedback)
            self.assertNotIn("至少需要一条全参数正向用例", feedback)
            return json.dumps(good)

        factory = _Factory(respond)
        output = await run_api_stage(
            stage="api_design",
            input_text=json.dumps({"apiExtraction": baseline}),
            session_key="run-1",
            from_config=factory,
        )
        self.assertEqual(len(factory.bot.calls), 2)
        self.assertEqual(json.loads(output), validate_design_object(good, baseline))

    async def test_design_repairs_shape_conflicts_and_coverage_together(self) -> None:
        names = ["first", "repeated", "later", "missing"]
        baseline = extraction(names)
        baseline["first"]["headers"] = {"trace": "string (可选)"}
        baseline["later"]["json"] = {"note": "string (可选)", "other": "string (可选)"}
        good = design_for(names)
        first = good["interfaces"]["first"]
        first["cases"].append(
            positive_case(
                "first_min",
                "first min",
                patch={"headers": [{"op": "remove", "path": "/trace"}]},
            )
        )
        good["interfaces"]["later"]["cases"].append(
            positive_case(
                "later_min", "later min", patch={"json": [{"op": "remove", "path": "/note"}]}
            )
        )
        bad = deepcopy(good)
        del bad["interfaces"]["missing"]
        bad["interfaces"]["extra"] = None
        bad_first = bad["interfaces"]["first"]
        bad_first["cases"][1]["intent"] = 7
        bad_first["cases"][2]["patch"] = {"query": [{"op": "remove", "path": "/q"}]}
        bad_first["uncovered"] = [None]
        first_full = bad_first["cases"][0]
        repeated_full = bad["interfaces"]["repeated"]["cases"][0]
        repeated_full.update(id=first_full["id"], title=f" {first_full['title'].upper()} ")
        bad["interfaces"]["repeated"]["cases"][1]["category"] = []
        bad["interfaces"]["later"]["cases"].pop()

        def respond(message: str) -> str:
            if "【校验问题】" not in message:
                return json.dumps(bad)
            feedback = message.rsplit("【校验问题】\n", 1)[1]
            for issue in (
                "接口集合必须与提取产物一致（缺少 ['missing']，多出 1 个）",
                "interfaces.first.cases[1].intent",
                "interfaces.first.cases[2]: 正向用例不能删除必传字段：query/q",
                "interfaces.first.uncovered[0]",
                "interfaces.first: 存在可选字段",
                "interfaces.repeated: 用例 id 重复",
                "interfaces.repeated: 用例 title 重复",
                "interfaces.repeated.cases[1].category",
                "interfaces.later: 存在可选字段",
            ):
                self.assertIn(issue, feedback)
            self.assertNotIn("缺少必填缺失用例：query/q", feedback)
            return json.dumps(good)

        factory = _Factory(respond)
        output = await run_api_stage(
            stage="api_design",
            input_text=json.dumps({"apiExtraction": baseline}),
            session_key="run-1",
            from_config=factory,
        )
        self.assertEqual(len(factory.bot.calls), 2)
        self.assertEqual(json.loads(output), validate_design_object(good, baseline))
        for collect in (False, True):
            with self.assertRaises(DesignValidationError):
                validate_design_object(bad, baseline, collect_issues=collect)

    async def test_design_does_not_retry_unexpected_validator_failure(self) -> None:
        name = "read_alpha"
        factory = _Factory(lambda _: json.dumps(design_for([name])))
        with (
            patch(
                "testing_agent_ai_worker.tasks.api_case_generate.design_contract._validate_case",
                side_effect=RuntimeError("validator failed unexpectedly"),
            ),
            self.assertRaisesRegex(RuntimeError, "unexpectedly"),
        ):
            await run_api_stage(
                stage="api_design",
                input_text=json.dumps({"apiExtraction": extraction([name])}),
                session_key="run-1",
                from_config=factory,
            )
        self.assertEqual(len(factory.bot.calls), 1)

    async def test_design_batch_repairs_mixed_missing_case_and_generates_from_frozen_inputs(self):
        detail_base, detail_design = tasks_detail()
        auth = {"Authorization": "Bearer {{access_token}}"}
        presign_base = {
            "method": "POST",
            "path": "/files/presign",
            "headers": detail_base["headers"],
            "json": {"filename": "string (必传)", "contentType": "string (可选)"},
        }
        names = ["tasks_detail", "files_presign", *NAMES[:3]]
        extracted = {
            "tasks_detail": detail_base,
            "files_presign": presign_base,
            **extraction(NAMES[:3]),
        }
        designed = {
            "schemaVersion": DESIGN_SCHEMA_VERSION,
            "interfaces": {
                "tasks_detail": detail_design,
                "files_presign": {
                    "method": presign_base["method"],
                    "path": presign_base["path"],
                    "cases": [
                        positive_case("presign_full", "预签名-全参数"),
                        positive_case(
                            "presign_minimal",
                            "预签名-最小参数",
                            patch={"json": [{"op": "remove", "path": "/contentType"}]},
                        ),
                        missing_case("files_presign", "headers", "Authorization"),
                        missing_case("files_presign", "json", "filename"),
                    ],
                    "uncovered": [],
                },
                **design_for(NAMES[:3])["interfaces"],
            },
        }
        invalid = deepcopy(designed)
        invalid["interfaces"]["files_presign"]["cases"][3]["patch"]["json"].append(
            {"op": "replace", "path": "/contentType", "value": "text/plain"}
        )
        workspace = self.enterContext(tempfile.TemporaryDirectory())
        extraction_runner = _Factory(lambda _: json.dumps(extracted))
        frozen = await run_api_stage(
            stage="interface_extract",
            input_text=json.dumps(
                {
                    "interfaces": [
                        {"path": item["path"], "method": item["method"]}
                        for item in extracted.values()
                    ]
                }
            ),
            session_key="first-batch",
            workspace=workspace,
            from_config=extraction_runner,
        )

        def design_response(message: str) -> str:
            payload = prompt_payload(message)
            self.assertEqual(payload["batch"]["interfaceNames"], names)
            self.assertEqual(payload["apiExtraction"], extracted)
            if "【校验问题】" in message:
                self.assertIn("interfaces.files_presign.cases[3]", message)
                self.assertIn("多余操作：json/contentType (replace)", message)
                return json.dumps(designed)
            return json.dumps(invalid)

        design_runner = _Factory(design_response)
        approved = await run_api_stage(
            stage="api_design",
            input_text=json.dumps({"apiExtraction": json.loads(frozen)}),
            session_key="first-batch",
            workspace=workspace,
            from_config=design_runner,
        )
        self.assertEqual(json.loads(approved), designed)
        self.assertEqual(len(extraction_runner.bot.calls), 1)
        self.assertEqual(len(design_runner.bot.calls), 2)

        rows = []
        for index, case in enumerate(detail_design["cases"], start=1):
            row = yaml_case(index, case, body={}, headers={} if index == 2 else auth)
            row.pop("bodyJson")
            row.update(
                method="GET",
                bodyType="none",
                urlTemplate="/tasks/invalid" if index == 3 else "/tasks/{id}",
            )
            rows.append(row)
        for index, (case, body) in enumerate(
            zip(
                designed["interfaces"]["files_presign"]["cases"],
                [
                    {"filename": "example.txt", "contentType": "text/plain"},
                    {"filename": "example.txt"},
                    {"filename": "example.txt", "contentType": "text/plain"},
                    {"contentType": "text/plain"},
                ],
                strict=True,
            ),
            start=4,
        ):
            row = yaml_case(index, case, body=body, headers={} if index == 6 else auth)
            row.update(urlTemplate="/files/presign")
            rows.append(row)
        rows.extend(
            yaml.safe_load(
                yaml_for(
                    {
                        "apiDesign": design_for(NAMES[:3]),
                        "batch": {"startOrderNo": len(rows) + 1},
                    }
                )
            )["cases"]
        )

        def generate_response(message: str) -> str:
            payload = prompt_payload(message)
            start = payload["batch"]["startOrderNo"] - 1
            count = sum(len(item["cases"]) for item in payload["apiDesign"]["interfaces"].values())
            return yaml.safe_dump({"cases": rows[start : start + count]}, allow_unicode=True)

        generation_runner = _Factory(generate_response)
        generated = await run_api_stage(
            stage="generate",
            input_text=json.dumps(
                {"apiExtraction": json.loads(frozen), "apiDesign": json.loads(approved)}
            ),
            session_key="first-batch",
            workspace=workspace,
            from_config=generation_runner,
        )
        self.assertEqual(len(generation_runner.bot.calls), 2)
        self.assertEqual(
            [case["name"] for case in yaml.safe_load(generated)["cases"]],
            [case["name"] for case in rows],
        )

    async def test_checkpoint_extraction_passes_input_and_validation_feedback_to_skill(
        self,
    ) -> None:
        source = json.dumps({"interfaces": [{"path": "/api/read_alpha", "method": "GET"}]})
        user_instruction = "优先保留查询参数"
        factory = _Factory(
            lambda message: json.dumps(extraction(NAMES[:1])) if "【校验问题】" in message else "{}"
        )
        result = await run_api_stage(
            stage="interface_extract",
            input_text=source,
            session_key="run-1",
            extra_instruction=user_instruction,
            from_config=factory,
        )

        self.assertEqual(json.loads(result), extraction(NAMES[:1]))
        first, retry = factory.bot.calls
        skill_line, body, extra = first.split("\n\n", 2)
        self.assertIn("mtx-extract-interface-test-config", skill_line)
        self.assertEqual(body, source)
        self.assertEqual(extra, user_instruction)
        self.assertIn(source, retry)
        self.assertIn("【校验问题】", retry)

    async def test_design_uses_five_interface_batches_and_restores_order(self) -> None:
        workspace = self.enterContext(tempfile.TemporaryDirectory())
        events: list[dict] = []
        user_instruction = "保留业务术语"

        def respond(message: str) -> str:
            payload = prompt_payload(message)
            return json.dumps(design_for(payload["batch"]["interfaceNames"]))

        factory = _Factory(respond)
        output = await run_api_stage(
            stage="api_design",
            input_text=json.dumps(
                {
                    "apiExtraction": extraction(NAMES),
                    "requirement": {"requirementId": "r1", "name": "需求"},
                }
            ),
            session_key="run-1",
            workspace=workspace,
            extra_instruction=user_instruction,
            from_config=factory,
            on_validation_progress=events.append,
        )

        result = json.loads(output)
        self.assertEqual(list(result["interfaces"]), NAMES)
        self.assertEqual(len(factory.bot.calls), 2)
        for message in factory.bot.calls:
            skill_line, _, extra = message.split("\n\n", 2)
            self.assertIn("api-case-designer", skill_line)
            self.assertEqual(extra, user_instruction)
        self.assertTrue(
            any(
                event.get("batchIndex") == 1
                and event.get("batchCount") == 2
                and "interfaceNames" not in event
                for event in events
            )
        )
        self.assertTrue(
            any(event.get("batchIndex") == 2 and "interfaceNames" not in event for event in events)
        )

    async def test_generation_uses_ten_case_batches_with_global_order(self) -> None:
        workspace = self.enterContext(tempfile.TemporaryDirectory())
        events: list[dict] = []
        extraction_data = extraction(NAMES)
        design = design_for(NAMES)
        extra_instruction = "沿用本次需求中的术语"

        factory = _Factory(lambda message: yaml_for(prompt_payload(message)))
        output = await run_api_stage(
            stage="generate",
            input_text=json.dumps(
                {
                    "apiExtraction": extraction_data,
                    "apiDesign": design,
                    "requirement": {"requirementId": "r1", "name": "需求"},
                }
            ),
            session_key="run-1",
            workspace=workspace,
            extra_instruction=extra_instruction,
            from_config=factory,
            on_validation_progress=events.append,
        )

        parsed = yaml.safe_load(output)
        self.assertEqual(len(parsed["cases"]), 12)
        self.assertEqual([case["orderNo"] for case in parsed["cases"]], list(range(1, 13)))
        self.assertEqual(len(factory.bot.calls), 2)
        case_ids = [
            case["id"] for interface in design["interfaces"].values() for case in interface["cases"]
        ]
        for index, message in enumerate(factory.bot.calls, 1):
            with self.subTest(batch=index):
                skill_prompt, body, instruction = message.split("\n\n", 2)
                self.assertIn("mtx-generate-api-test-case", skill_prompt)
                self.assertEqual(instruction, extra_instruction)
                start = (index - 1) * 10
                self.assertEqual(
                    json.loads(body)["batch"],
                    {
                        "index": index,
                        "total": 2,
                        "caseIds": case_ids[start : start + 10],
                        "startOrderNo": start + 1,
                    },
                )
        self.assertTrue(
            any(event.get("batchIndex") == 1 and event.get("batchCount") == 2 for event in events)
        )
        self.assertTrue(
            any(event.get("batchIndex") == 2 and event.get("endOrderNo") == 12 for event in events)
        )

    async def test_revision_reads_current_yaml_once_and_preserves_batch_order(self):
        from testing_agent_ai_worker.tasks.api_case_generate import generation_batches

        current = {"cases": [{"orderNo": n} for n in [12, 2, 11, 1, 10, 13]]}
        factory = _Factory(lambda message: yaml_for(prompt_payload(message)))
        with patch.object(
            generation_batches, "parse_yaml", wraps=generation_batches.parse_yaml
        ) as parse:
            await run_api_stage(
                stage="generate",
                input_text=json.dumps(
                    {
                        "apiExtraction": extraction(NAMES),
                        "apiDesign": design_for(NAMES),
                        "requirement": {"requirementId": "r1"},
                        "currentYaml": yaml.safe_dump(current),
                        "revisionInstruction": "修订断言",
                    }
                ),
                session_key="revision",
                workspace=self.enterContext(tempfile.TemporaryDirectory()),
                from_config=factory,
            )
        parse.assert_called_once()
        orders = [
            [row["orderNo"] for row in yaml.safe_load(prompt_payload(call)["currentYaml"])["cases"]]
            for call in factory.bot.calls
        ]
        self.assertEqual(orders, [[2, 1, 10], [12, 11]])

    async def test_design_revision_passes_current_subset(self) -> None:
        workspace = self.enterContext(tempfile.TemporaryDirectory())
        extraction_data = extraction(NAMES[:6])
        current = design_for(NAMES[:6])
        seen: list[dict] = []

        def respond(message: str) -> str:
            payload = prompt_payload(message)
            seen.append(payload)
            return json.dumps(design_for(payload["batch"]["interfaceNames"]))

        await run_api_stage(
            stage="api_design",
            input_text=json.dumps(
                {
                    "apiExtraction": extraction_data,
                    "currentDesign": current,
                    "revisionInstruction": "增加管理员角色场景",
                    "requirement": {"requirementId": "r1"},
                }
            ),
            session_key="run-1",
            workspace=workspace,
            from_config=_Factory(respond),
        )

        self.assertEqual(seen[0]["revisionInstruction"], "增加管理员角色场景")
        self.assertIn("read_alpha", seen[0]["currentDesign"]["interfaces"])
        self.assertNotIn("read_zeta", seen[0]["currentDesign"]["interfaces"])

    async def test_design_batch_failure_reports_batch_and_interfaces(self) -> None:
        workspace = self.enterContext(tempfile.TemporaryDirectory())
        calls = {"count": 0}

        def respond(message: str) -> str:
            calls["count"] += 1
            payload = prompt_payload(message)
            if payload["batch"]["index"] == 2:
                return "not-json"
            return json.dumps(design_for(payload["batch"]["interfaceNames"]))

        with self.assertRaisesRegex(ValueError, r"接口用例设计第 2/2 批（接口 read_zeta）失败"):
            await run_api_stage(
                stage="api_design",
                input_text=json.dumps(
                    {
                        "apiExtraction": extraction(NAMES),
                        "requirement": {"requirementId": "r1"},
                    }
                ),
                session_key="run-1",
                workspace=workspace,
                from_config=_Factory(respond),
            )
        self.assertEqual(calls["count"], 4)

    async def test_design_repairs_minimum_and_required_gaps_in_one_round(self) -> None:
        cleaning, upload = NAMES[-2:]
        names = [*(f"batch_fixture_{i}" for i in range(15)), *NAMES[1:]]
        baseline = extraction(names)
        baseline[cleaning]["headers"] = {"Content-Type": "string (可选)"}
        baseline[upload]["json"] = {
            "status": "string (必传)",
            "progress": "integer (必传)",
            "deviceCode": "string (必传)",
            "note": "string (可选)",
        }
        bad = design_for(names[-5:])
        cases = bad["interfaces"][upload]["cases"]
        cases.extend(missing_case(upload, "json", field) for field in ("status", "progress"))
        cases.insert(
            1,
            positive_case(
                "upload_min",
                "上传最小参数",
                patch={
                    "json": [
                        {"op": "remove", "path": "/deviceCode"},
                        {"op": "remove", "path": "/note"},
                    ]
                },
            ),
        )
        good = deepcopy(bad)
        good["interfaces"][cleaning]["cases"].insert(
            1,
            positive_case(
                "cleaning_min",
                "清洗最小参数",
                patch={"headers": [{"op": "remove", "path": "/Content-Type"}]},
            ),
        )
        good_upload = good["interfaces"][upload]
        good_upload["cases"][1]["patch"]["json"].pop(0)
        good_upload["uncovered"] = [
            {
                "kind": "required",
                "section": "json",
                "field": "/deviceCode",
                "constraint": "required",
                "reason": "soft_cap",
            }
        ]
        events = []

        def respond(message: str) -> str:
            payload = prompt_payload(message)
            if payload["batch"]["index"] < 4:
                return json.dumps(design_for(payload["batch"]["interfaceNames"]))
            if "【校验问题】" not in message:
                return json.dumps(bad)
            feedback = message.rsplit("【校验问题】\n", 1)[1]
            self.assertIn(f"interfaces.{cleaning}: 存在可选字段", feedback)
            self.assertIn(
                f"interfaces.{upload}.cases[1]: 正向用例不能删除必传字段：json/deviceCode", feedback
            )
            self.assertIn(
                f"interfaces.{upload}: 超出上限的必填约束必须写入 uncovered，缺少：json/deviceCode",
                feedback,
            )
            self.assertIn('"field":"/deviceCode"', feedback)
            self.assertIn('"reason":"soft_cap"', feedback)
            self.assertEqual(
                payload["requestCoverage"][upload]["required"],
                [
                    {"section": "query", "field": "/q"},
                    {"section": "json", "field": "/status"},
                    {"section": "json", "field": "/progress"},
                    {"section": "json", "field": "/deviceCode"},
                ],
            )
            return json.dumps(good)

        factory = _Factory(respond)
        output = await run_api_stage(
            stage="api_design",
            input_text=json.dumps({"apiExtraction": baseline}),
            session_key="run-1",
            from_config=factory,
            on_validation_progress=events.append,
        )
        self.assertEqual(len(factory.bot.calls), 5)
        self.assertEqual(
            [e["batchIndex"] for e in events if e["status"] == "validated"], [1, 2, 3, 4]
        )
        self.assertEqual(json.loads(output)["interfaces"][upload], good_upload)

    async def test_generation_batch_failure_reports_case_range(self) -> None:
        workspace = self.enterContext(tempfile.TemporaryDirectory())

        def respond(message: str) -> str:
            payload = prompt_payload(message)
            if payload["batch"]["index"] == 2:
                return yaml.safe_dump({"cases": []}, allow_unicode=True)
            return yaml_for(payload)

        factory = _Factory(respond)
        with self.assertRaisesRegex(ValueError, r"API 用例生成第 2/2 批（用例 11-12）失败"):
            await run_api_stage(
                stage="generate",
                input_text=json.dumps(
                    {
                        "apiExtraction": extraction(NAMES),
                        "apiDesign": design_for(NAMES),
                        "requirement": {"requirementId": "r1"},
                    }
                ),
                session_key="run-1",
                workspace=workspace,
                from_config=factory,
            )
        self.assertEqual(len(factory.bot.calls), 4)
        second_batch = prompt_payload(factory.bot.calls[1])["batch"]
        for message in factory.bot.calls[2:]:
            self.assertEqual(prompt_payload(message)["batch"], second_batch)
            self.assertIn("cases: []", message)
            self.assertIn("【校验问题】", message)


if __name__ == "__main__":
    unittest.main()
