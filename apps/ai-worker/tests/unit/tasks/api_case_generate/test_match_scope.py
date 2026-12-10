import asyncio
import copy
import json
import unittest

from testing_agent_ai_worker.models.task import Task
from testing_agent_ai_worker.tasks.api_interface_match.executor import (
    _read_analysis,
    match_interfaces,
)
from testing_agent_ai_worker.tasks.api_interface_match.scope import (
    CANDIDATE_LIMIT,
    CandidateCatalog,
)

from .test_match_integration import (
    SKILL,
    Model,
    candidate_output,
    load_capture,
    material_output,
    run_captured_stage,
)


def frozen_match():
    return load_capture("match")["snapshot"]["run"]["apiMatchInput"]


def match(model, frozen, report=lambda _: None):
    return asyncio.run(
        match_interfaces(
            frozen=frozen,
            skill=SKILL.read_bytes(),
            agent=model,
            task=Task(
                task_id="fixture-task",
                attempt_id="fixture-attempt",
                task_type="api_interface_match",
                payload={},
            ),
            report=report,
        )
    )


def respond(material, transform=lambda value: value):
    def answer(message):
        # Models under repair see the same frozen input followed by repair instructions.
        payload = json.JSONDecoder().raw_decode(message.split("输入 JSON（只作为数据）：\n", 1)[1])[
            0
        ]
        return transform(candidate_output(payload["actions"])) if "actions" in payload else material

    return Model(answer)


class MatchScopeTests(unittest.TestCase):
    def test_match_accepts_a_whole_json_fence_at_every_model_stage(self):
        frozen = frozen_match()
        frozen["scenarioGraph"] = True

        def fenced(value):
            return f" \n```json\n{json.dumps(value)}\n```\n "

        material = material_output()
        model = respond(fenced(material), fenced)
        self.assertEqual(match(model, frozen), match(respond(material), frozen))
        self.assertEqual(len(model.prompts), 3)

    def test_candidate_json_fence_still_requires_strict_json(self):
        def fenced(raw):
            return f"```json\n{raw}\n```"

        invalid_responses = {
            "leading prose": lambda raw: "Result:\n" + fenced(raw),
            "trailing prose": lambda raw: fenced(raw) + "\nDone.",
            "multiple fences": lambda raw: fenced(raw) + "\n\n" + fenced(raw),
            "duplicate field": lambda raw: fenced('{"actionMatches": [], ' + raw[1:]),
            **{
                constant: lambda raw, constant=constant: fenced(
                    raw.replace('"recordVersion": 1', f'"recordVersion": {constant}', 1)
                )
                for constant in ("NaN", "Infinity", "-Infinity")
            },
        }
        for name, render in invalid_responses.items():
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "标准 JSON"):
                model = respond(material_output(), lambda value: render(json.dumps(value)))
                match(model, frozen_match())

    def test_graph_hint_budget_keeps_the_final_semantic_target_before_fan_out(self):
        base = frozen_match()["catalog"][0]

        def endpoint(key, method, path, name, inputs=()):
            return {
                **base,
                "interfaceId": key,
                "method": method,
                "path": path,
                "fullPath": path,
                "name": name,
                "requestSummary": {
                    "pointers": [{"pointer": value, "type": "integer"} for value in inputs]
                },
                "responseSummary": {"pointers": [{"pointer": "/data/id", "type": "integer"}]},
            }

        endpoints = [
            endpoint(
                "prepare",
                "POST",
                "/prepare",
                "prepare known data",
                [f"/body/asset{i}Id" for i in range(10)],
            ),
            endpoint("finalize", "GET", "/finalize", "finalize sticker"),
            *(
                endpoint(f"asset-{i}-{j}", "POST", f"/area{j}/asset{i}", "create asset")
                for i in range(10)
                for j in range(2)
            ),
        ]
        final = {
            "actionId": "final",
            "order": 2,
            "verb": "finalize",
            "object": "sticker",
            "preconditions": [],
        }
        prepare = {**final, "actionId": "prepare", "order": 1, "verb": "prepare", "object": "data"}
        scenario = {"title": "finalize sticker", "actions": [prepare, final]}
        references = {"prepare": [(None, "POST", "/prepare", None)], "final": []}

        for catalog in (endpoints, endpoints[::-1]):
            with self.subTest(first=catalog[0]["interfaceId"]):
                search = CandidateCatalog({row["interfaceId"]: row for row in catalog}, [])
                candidates, direct, _, _ = search.retrieve(final, [], prefer_names=True)
                self.assertEqual(candidates[0]["interfaceId"], "finalize")
                self.assertFalse(direct)
                hints = search.dependency_hints(scenario, references)
                self.assertEqual(len(hints), CANDIDATE_LIMIT)
                self.assertEqual([row["interfaceId"] for row in hints[:2]], ["finalize", "prepare"])

    def test_graph_hint_budget_keeps_providers_of_the_best_ranked_target(self):
        base = frozen_match()["catalog"][0]

        def endpoint(key, path, *, method="POST", name="prepare", inputs=()):
            return {
                **base,
                "interfaceId": key,
                "method": method,
                "name": name,
                "path": path,
                "fullPath": path,
                "requestSummary": {
                    "pointers": [
                        {"pointer": pointer, "type": "integer", "required": True}
                        for pointer in inputs
                    ]
                },
                "responseSummary": {"pointers": [{"pointer": "/data/id", "type": "integer"}]},
            }

        endpoints = [
            endpoint(
                "archive",
                "/records/archive/{recordId}",
                name="archive record",
                inputs=("/path/recordId",),
            ),
            endpoint("record", "/parents/{id}/records", inputs=("/path/id", "/body/jobId")),
            endpoint("other-record", "/staging/records"),
            endpoint("job", "/parents/{id}/jobs", inputs=("/path/id",)),
            endpoint("parent", "/parents"),
            *[
                endpoint(
                    f"overview-{i:02}",
                    f"/records/overview/{i}",
                    method="GET",
                    name="archive record",
                )
                for i in range(30)
            ],
        ]
        action = {
            "actionId": "archive",
            "order": 1,
            "verb": "archive",
            "object": "record",
            "preconditions": [],
        }
        scenario = {"title": "archive record", "actions": [action]}
        hints = [
            row["interfaceId"]
            for row in CandidateCatalog(
                {row["interfaceId"]: row for row in endpoints}, []
            ).dependency_hints(scenario, {"archive": []})
        ]
        self.assertEqual(hints[0], "archive")
        self.assertLessEqual(len(hints), CANDIDATE_LIMIT)
        self.assertTrue({"record", "other-record", "job", "parent"} <= set(hints[:8]))

    def test_material_reference_diagnostics_share_one_display_limit(self):
        blocks = {row["sourceBlockId"]: row for row in frozen_match()["materialBlocks"]}
        material = material_output()
        material["evidence"].append(
            {"evidenceId": "extra", "sourceBlockId": "B1", "quote": "不存在的摘引"}
        )
        material["scenarios"][0]["dependencies"] = [
            {
                "fromActionId": "unknown",
                "toActionId": "create",
                "kind": "sequence",
                "sourceBlockIds": ["B1"],
            }
        ]
        gap = {"scenarioId": "order", "code": "state_unknown", "detail": "状态待核验"}
        material["coverageGaps"] = [gap]
        expected = [
            "/evidence/1/quote 必须逐字摘自所指冻结材料块",
            "/scenarios/0/dependencies/0/fromActionId 必须引用本次输出的先行动作",
            *(
                f"/coverageGaps/0/evidenceIds/{index} 未在本次结果的 evidence 声明"
                for index in range(18)
            ),
        ]
        for total in (20, 21, 23):
            with self.subTest(total=total):
                gap["evidenceIds"] = ["missing"] * (total - 2)
                with self.assertRaises(ValueError) as raised:
                    _read_analysis(json.dumps(material), blocks)
                details = expected.copy()
                if total > 20:
                    details.append(f"另有 {total - 20} 项同类错误")
                self.assertEqual(str(raised.exception), "；".join(details))

    def test_material_rejects_a_gap_error_after_twenty_valid_links(self):
        blocks = {row["sourceBlockId"]: row for row in frozen_match()["materialBlocks"]}
        material = material_output()
        material["coverageGaps"] = [
            {
                "scenarioId": "order",
                "code": "state_unknown",
                "detail": "状态待核验",
                "evidenceIds": ["ev"] * 20 + ["missing"],
            }
        ]
        with self.assertRaisesRegex(
            ValueError, "缺口引用未知约束或证据：/coverageGaps/0/evidenceIds/20"
        ):
            _read_analysis(json.dumps(material), blocks)

    def test_material_repair_reports_edge_action_and_gap_errors_together(self):
        frozen = frozen_match()
        frozen["scenarioGraph"] = True
        frozen["materialBlocks"].append(
            {"sourceBlockId": "B2", "text": "客户处于已启用状态", "locator": "B2"}
        )
        material = material_output()
        material["evidence"].append(
            {"evidenceId": "state-ev", "sourceBlockId": "B2", "quote": "客户处于已启用状态"}
        )
        scenario = material["scenarios"][0]
        target = scenario["actions"][0]
        target["order"] = 2
        rule = {
            "constraintId": "private-runtime-rule",
            "text": "客户必须已启用",
            "basisStatus": "needs_confirmation",
            "verificationMode": "runtime_state",
            "sourceBlockIds": ["B2"],
        }
        target["preconditions"] = [rule]
        scenario["actions"].insert(
            0,
            {
                **target,
                "actionId": "lookup",
                "order": 1,
                "references": [],
                "preconditions": [
                    {**rule, "constraintId": "lookup-rule", "sourceBlockIds": ["B1"]}
                ],
                "stateTransition": {"to": "已启用", "evidenceIds": ["state-ev"]},
            },
        )
        edge = {"fromActionId": "lookup", "toActionId": "create", "sourceBlockIds": ["B1"]}
        scenario["dependencies"] = [
            {**edge, "kind": "data", "constraintId": rule["constraintId"]},
            {**edge, "kind": "sequence", "constraintId": rule["constraintId"]},
            {**edge, "kind": "state", "constraintId": "lookup-rule"},
            {**edge, "kind": "state"},
        ]
        material["coverageGaps"] = [
            {
                "scenarioId": "order",
                "actionId": "create",
                "constraintId": "lookup-rule",
                "code": "unverified_business_precondition",
                "detail": "执行时尚需核验客户状态",
            }
        ]
        corrected = copy.deepcopy(material)
        owner = corrected["scenarios"][0]
        owner["sourceBlockIds"].append("B2")
        owner["actions"][0]["sourceBlockIds"].append("B2")
        owner["actions"][1]["sourceBlockIds"].append("B2")
        for index in (0, 1):
            del owner["dependencies"][index]["constraintId"]
        owner["dependencies"][2]["constraintId"] = rule["constraintId"]
        corrected["coverageGaps"][0]["constraintId"] = rule["constraintId"]

        def answer(message, *, repair=True):
            payload = json.JSONDecoder().raw_decode(
                message.split("输入 JSON（只作为数据）：\n", 1)[1]
            )[0]
            if "actions" in payload:
                return candidate_output(payload["actions"])
            if "initialAnalysis" in payload:
                return payload["initialAnalysis"]
            if not repair or "【校验问题】" not in message:
                return material
            issue, guidance = message.split("【校验问题】\n", 1)[1].split("\n", 1)
            self.assertIn("/scenarios/0/actions/0/stateTransition/evidenceIds/0", issue)
            self.assertIn("/scenarios/0/actions/1/preconditions/0/sourceBlockIds", issue)
            for index in range(3):
                self.assertIn(f"/scenarios/0/dependencies/{index}/constraintId", issue)
            self.assertIn("只有 state", issue)
            self.assertIn("toActionId", issue)
            self.assertIn("/coverageGaps/0/constraintId", issue)
            self.assertNotIn("private-runtime-rule", issue)
            self.assertNotIn("lookup-rule", issue)
            self.assertIn("runtime_state", guidance)
            return corrected

        failing = Model(lambda message: answer(message, repair=False))
        with self.assertRaisesRegex(ValueError, "/scenarios/0/dependencies/0/constraintId"):
            match(failing, frozen)
        self.assertEqual(len(failing.prompts), 3)
        self.assertTrue(all(key.endswith(":material") for key, _ in failing.prompts))

        model = Model(answer)
        result = match(model, frozen)
        phases = [key.rsplit(":", 1)[1] for key, _ in model.prompts]
        self.assertEqual(phases[:3], ["material", "material", "dependencies"])
        scenario = result["scenarios"][0]
        self.assertEqual(scenario["dependencies"], owner["dependencies"])
        self.assertEqual(scenario["actions"][1]["preconditions"], [rule])
        self.assertEqual(
            result["coverageGaps"], [{**corrected["coverageGaps"][0], "evidenceIds": []}]
        )

    def test_dependency_repair_locates_all_invalid_gap_links_and_keeps_the_gaps(self):
        frozen = frozen_match()
        frozen["scenarioGraph"] = True
        frozen["materialBlocks"].append(
            {"sourceBlockId": "B2", "text": "另一场景的状态说明", "locator": "B2"}
        )
        initial = material_output()
        initial["evidence"].append(
            {"evidenceId": "other-evidence", "sourceBlockId": "B2", "quote": "另一场景的状态说明"}
        )
        order = initial["scenarios"][0]
        peer = {**order["actions"][0], "actionId": "peer", "order": 2, "references": []}
        order["actions"][0]["order"] = 3
        order["actions"].insert(0, peer)
        peer["preconditions"] = [
            {
                "constraintId": "peer-rule",
                "text": "前置状态有待确认",
                "basisStatus": "needs_confirmation",
                "sourceBlockIds": ["B1"],
            }
        ]
        initial["scenarios"].append(
            {
                "scenarioId": "other",
                "title": "另一场景",
                "sourceBlockIds": ["B2"],
                "actions": [
                    {
                        **peer,
                        "actionId": "other-action",
                        "sourceBlockIds": ["B2"],
                        "preconditions": [],
                    }
                ],
            }
        )
        # The redacted live failure shape: an existing peer constraint and evidence
        # that exists in the result but belongs to another scenario.
        refined = copy.deepcopy(initial)
        refined["scenarios"][0]["unresolved"] = [
            {
                "code": "state_unknown",
                "scenarioId": "order",
                "actionId": "create",
                "constraintId": "peer-rule",
                "detail": "订单的前置状态未知",
            }
        ]
        refined["coverageGaps"] = [
            {
                "code": "conflict",
                "scenarioId": "order",
                "actionId": "create",
                "evidenceIds": ["other-evidence"],
                "detail": "目录与材料存在尚待确认的冲突",
            }
        ]
        corrected = copy.deepcopy(refined)
        corrected["scenarios"][0]["unresolved"][0]["actionId"] = "peer"
        corrected["coverageGaps"][0]["evidenceIds"] = ["ev"]

        def answer(message, *, repair):
            payload = json.JSONDecoder().raw_decode(
                message.split("输入 JSON（只作为数据）：\n", 1)[1]
            )[0]
            if "actions" in payload:
                result = candidate_output(payload["actions"])
                for row, entry in zip(result["actionMatches"], payload["actions"], strict=True):
                    for assessment in row["assessments"]:
                        assessment["evidenceIds"] = [
                            item["evidenceId"] for item in entry["evidence"]
                        ]
                return result
            if "initialAnalysis" not in payload:
                return initial
            if "【校验问题】" not in message or not repair:
                return refined
            issue = message.split("【校验问题】\n", 1)[1]
            self.assertIn("/scenarios/0/unresolved/0/constraintId", issue)
            self.assertIn("/coverageGaps/0/evidenceIds/0", issue)
            self.assertIn("保留缺口", issue)
            self.assertNotIn("other-evidence", issue)
            self.assertNotIn("peer-rule", issue)
            return corrected

        failing = Model(lambda message: answer(message, repair=False))
        with self.assertRaisesRegex(ValueError, "缺口引用未知约束或证据"):
            match(failing, frozen)
        self.assertEqual(len(failing.prompts), 4)
        self.assertTrue(all(key.endswith(":dependencies") for key, _ in failing.prompts[1:]))

        passing = Model(lambda message: answer(message, repair=True))
        result = match(passing, frozen)
        self.assertEqual(
            result["scenarios"][0]["unresolved"][0],
            {
                **corrected["scenarios"][0]["unresolved"][0],
                "evidenceIds": [],
            },
        )
        self.assertEqual(result["coverageGaps"], corrected["coverageGaps"])
        self.assertTrue(any(row["assessments"] for row in result["actionMatches"]))

    def test_graph_refinement_finds_provider_after_material_goals_regardless_of_catalog_order(self):
        frozen = frozen_match()
        frozen["scenarioGraph"] = True
        frozen["materialBlocks"][0]["text"] = "先创建订单，再查询 GET /orders/{id}"
        material = material_output()
        material["evidence"][0]["quote"] = "GET /orders/{id}"
        target = material["scenarios"][0]["actions"][0]
        target.update(actionId="detail", verb="查询", object="订单详情")
        target["references"][0].update(method="GET", path="/orders/{id}")
        provider = {
            **frozen["catalog"][0],
            "name": "创建订单",
            "responseSummary": {"pointers": [{"pointer": "/data/id", "type": "integer"}]},
        }
        detail = {
            **provider,
            "interfaceId": "orders-detail",
            "name": "查询订单详情",
            "method": "GET",
            "path": "/orders/{id}",
            "fullPath": "/orders/{id}",
            "requestSummary": {
                "pointers": [{"pointer": "/path/id", "type": "integer", "required": True}]
            },
        }
        unrelated = [
            {
                **provider,
                "name": "辅助接口",
                "interfaceId": f"misc-{i:02}",
                "path": f"/misc/{i}",
                "fullPath": f"/misc/{i}",
            }
            for i in range(80)
        ]
        refined = copy.deepcopy(material)
        actions = refined["scenarios"][0]["actions"]
        actions[0]["order"] = 2
        actions.insert(
            0,
            {
                **actions[0],
                "actionId": "create",
                "order": 1,
                "verb": "创建",
                "object": "订单",
                "references": [],
            },
        )
        refined["scenarios"][0]["dependencies"] = [
            {
                "fromActionId": "create",
                "toActionId": "detail",
                "kind": "data",
                "sourceBlockIds": ["B1"],
                "binding": {"fromPointer": "/data/id", "toPointer": "/path/id"},
            }
        ]

        def answer(message):
            payload = json.loads(message.split("输入 JSON（只作为数据）：\n", 1)[1])
            if "actions" in payload:
                return candidate_output(payload["actions"])
            if "initialAnalysis" in payload:
                self.assertEqual(
                    [row["interfaceId"] for row in payload["dependencyHints"]["order"]],
                    ["orders-detail", "orders-create"],
                )
                self.assertEqual(
                    payload["initialAnalysis"]["scenarios"][0]["actions"][0]["actionId"], "detail"
                )
                return refined
            self.assertNotIn("dependencyDirectory", payload)
            self.assertNotIn("dependencyHints", payload)
            return material

        for catalog in (unrelated + [provider, detail], [detail, provider] + unrelated):
            with self.subTest(last_catalog_id=catalog[-1]["interfaceId"]):
                frozen["catalog"] = catalog
                result = match(Model(answer), frozen)
                self.assertEqual(
                    [row["actionId"] for row in result["actionMatches"]], ["create", "detail"]
                )
                self.assertEqual(
                    result["scenarios"][0]["dependencies"][0]["binding"]["fromPointer"], "/data/id"
                )

    def test_match_logs_each_batch_and_repair_without_payloads(self):
        frozen = frozen_match()
        frozen["materialBlocks"][0]["text"] += " material-marker"
        frozen["catalog"][0]["requestSummary"]["fields"] = ["body-marker"]
        material = material_output()
        actions = material["scenarios"][0]["actions"]
        actions.extend(
            {**actions[0], "actionId": f"action-{order}", "order": order}
            for order in range(5, 1, -1)
        )
        actions[0]["object"] = "model-output-marker"
        attempts = 0

        def repair_once(output):
            nonlocal attempts
            attempts += 1
            return "repair-output-marker" if attempts == 1 else output

        progress = []
        model = respond(material, repair_once)
        with self.assertLogs("testing_agent_ai_worker", "INFO") as logs:
            result = match(model, frozen, progress.append)
        self.assertEqual(
            progress,
            [
                {"status": "material_analysis"},
                {"status": "candidate_analysis", "batchIndex": 1},
                {"stage": "match", "repairAttempt": 1, "maxRepairs": 2, "status": "repairing"},
                {"status": "candidate_analysis", "batchIndex": 2},
            ],
        )
        self.assertEqual(
            [row["actionId"] for row in result["actionMatches"]],
            ["create", "action-2", "action-3", "action-4", "action-5"],
        )
        self.assertEqual(
            [key for key, _ in model.prompts],
            [f"fixture-attempt:match:{suffix}" for suffix in ("material", "1", "1", "2")],
        )
        expected = [
            ("INFO", "material_analysis", "started", 1, 1, 1, 0, 0),
            ("INFO", "material_analysis", "completed", 1, 1, 1, 0, 0),
            ("INFO", "candidate_analysis", "started", 1, 2, 4, 4, 0),
            ("WARNING", "candidate_analysis", "repairing", 1, 2, 4, 4, 1),
            ("INFO", "candidate_analysis", "completed", 1, 2, 4, 4, 1),
            ("INFO", "candidate_analysis", "started", 2, 2, 1, 1, 0),
            ("INFO", "candidate_analysis", "completed", 2, 2, 1, 1, 0),
        ]
        self.assertEqual(len(logs.records), len(expected))
        for record, (level, phase, status, batch, total, inputs, candidates, repair) in zip(
            logs.records, expected, strict=True
        ):
            self.assertEqual(record.levelname, level)
            self.assertRegex(
                record.getMessage(),
                r"^api_interface_match_call task_id=fixture-task attempt_id=fixture-attempt "
                rf"phase={phase} status={status} batch_index={batch} batch_count={total} "
                rf"input_count={inputs} candidate_count={candidates} repair_attempt={repair} "
                r"elapsed_ms=\d+$",
            )
        for marker in (
            "/orders",
            "material-marker",
            "body-marker",
            "model-output-marker",
            "repair-output-marker",
        ):
            self.assertNotIn(marker, "\n".join(logs.output))

    def test_match_logs_failed_batch_without_exception_text(self):
        material = material_output()
        actions = material["scenarios"][0]["actions"]
        actions.extend(
            {**actions[0], "actionId": f"action-{order}", "order": order} for order in range(2, 10)
        )
        error = RuntimeError("provider credential marker")

        def fail_second_batch(output):
            if output["actionMatches"][0]["actionId"] == "action-5":
                raise error
            return output

        progress = []
        with self.assertLogs("testing_agent_ai_worker", "INFO") as logs:
            with self.assertRaises(RuntimeError) as caught:
                match(respond(material, fail_second_batch), frozen_match(), progress.append)
        self.assertIs(caught.exception, error)
        self.assertEqual(
            progress,
            [
                {"status": "material_analysis"},
                {"status": "candidate_analysis", "batchIndex": 1},
                {"status": "candidate_analysis", "batchIndex": 2},
            ],
        )
        self.assertIn(
            "phase=candidate_analysis status=failed batch_index=2 batch_count=3", logs.output[-1]
        )
        self.assertNotIn("provider credential marker", "\n".join(logs.output))
        self.assertIsNone(logs.records[-1].exc_info)

    def test_no_candidates_only_logs_material_analysis(self):
        frozen = frozen_match()
        frozen["catalog"] = []
        progress = []
        model = respond(material_output())
        with self.assertLogs("testing_agent_ai_worker", "INFO") as logs:
            result = match(model, frozen, progress.append)
        self.assertEqual(progress, [{"status": "material_analysis"}])
        self.assertEqual(len(model.prompts), 1)
        self.assertFalse(result["actionMatches"][0]["assessments"])
        self.assertEqual(len(logs.output), 2)
        self.assertTrue(all("phase=material_analysis" in line for line in logs.output))

    def test_implicit_gap_inherits_action_scope_in_worker_result(self):
        material = material_output()
        scenario = material["scenarios"][0]
        create = scenario["actions"][0]
        create["preconditions"] = [
            {
                "constraintId": "local-rule",
                "text": "本动作约束",
                "basisStatus": "explicit",
                "sourceBlockIds": ["B1"],
            }
        ]
        peer = copy.deepcopy(create)
        peer.update(actionId="peer", order=2)
        peer["preconditions"][0]["constraintId"] = "peer-rule"
        scenario["actions"].append(peer)
        gap = {
            "code": "cross_request_state",
            "scenarioId": "order",
            "detail": "待核对",
            "constraintId": "peer-rule",
            "evidenceIds": ["ev"],
        }
        scenario["unresolved"] = [gap]
        material["coverageGaps"] = [gap]

        def assess(output, constraint_id, *, action_id=None):
            action_match = next(
                row for row in output["actionMatches"] if row["actionId"] == "create"
            )
            action_gap = {**gap, "constraintId": constraint_id}
            if action_id is not None:
                action_gap["actionId"] = action_id
            action_match["unresolved"] = [action_gap]
            return output

        wire = load_capture("match")
        bad = respond(material, lambda result: assess(result, "peer-rule"))
        with self.assertRaisesRegex(ValueError, "缺口引用未知约束或证据"):
            run_captured_stage(wire, "match", bad.responder)
        for action_id in (None, "create"):
            with self.subTest(action_id=action_id):
                good = respond(
                    material, lambda result: assess(result, "local-rule", action_id=action_id)
                )
                _, _, client = run_captured_stage(wire, "match", good.responder)
                config = json.loads(client.post.call_args.kwargs["json_body"]["configJson"])
                match_result = config["apiInterfaceMatch"]
                action_gap = match_result["actionMatches"][0]["unresolved"][0]
                self.assertEqual(action_gap["constraintId"], "local-rule")
                self.assertEqual(action_gap.get("actionId"), action_id)
                self.assertEqual(match_result["scenarios"][0]["unresolved"], [gap])
                self.assertEqual(match_result["coverageGaps"], [gap])

        material["coverageGaps"] = [{**gap, "actionId": "create"}]
        with self.assertRaisesRegex(ValueError, "缺口引用未知约束或证据"):
            run_captured_stage(wire, "match", respond(material).responder)

    def test_candidate_field_pointer_is_relative_to_the_delivered_summary(self):
        frozen = frozen_match()
        first = frozen["catalog"][0]
        first["requestSummary"]["fields"] = ["orderId"]
        first["requestSummary"]["nested/key"] = {"~label": None}
        frozen["repositories"].append({"softwareRepositoryId": "secondary", "status": "complete"})
        frozen["catalog"].append(
            {
                **first,
                "interfaceId": "orders-other",
                "softwareRepositoryId": "secondary",
                "requestSummary": {"query": ["otherRepoField"]},
            }
        )

        def add_pointer(value, pointer):
            for assessment in value["actionMatches"][0]["assessments"]:
                if assessment["candidateRef"]["interfaceId"] == "orders-create":
                    assessment["differences"][0]["fieldPath"] = pointer
            return value

        for pointer in ("/requestSummary/fields/0", "/requestSummary/nested~1key/~0label", None):
            with self.subTest(allowed=pointer):
                result = match(
                    respond(material_output(), lambda value: add_pointer(value, pointer)), frozen
                )
                differences = next(
                    row["differences"]
                    for row in result["actionMatches"][0]["assessments"]
                    if row["candidateRef"]["interfaceId"] == "orders-create"
                )
                self.assertEqual(differences[0].get("fieldPath"), pointer)
        for pointer in (
            "/requestSummary/missing",
            "/requestSummary/query/0",
            "/requestSummary/fields/01",
            "/requestSummary/nested~2key",
            "/definitionDigest",
        ):
            with self.subTest(rejected=pointer), self.assertRaisesRegex(ValueError, "接口证据指针"):
                match(respond(material_output(), lambda value: add_pointer(value, pointer)), frozen)

    def test_bad_duplicate_references_are_rejected_without_leaking_text(self):
        for kind in ("false_quote", "alternate_path", "duplicate"):
            with self.subTest(kind=kind):
                material = material_output()
                action = material["scenarios"][0]["actions"][0]
                if kind == "false_quote":
                    material["evidence"][0]["quote"] = "sensitive-fixture-marker"
                elif kind == "alternate_path":
                    action["references"][0]["path"] = "/sensitive-fixture-marker"
                else:
                    action["references"].append(copy.deepcopy(action["references"][0]))
                with self.assertRaises(ValueError) as caught:
                    match(respond(material), frozen_match())
                self.assertNotIn("sensitive-fixture-marker", str(caught.exception))

    def test_candidate_scope_rejects_unknown_duplicate_and_wrong_version(self):
        def edit(value, kind):
            assessments = value["actionMatches"][0]["assessments"]
            if kind == "duplicate":
                assessments.append(copy.deepcopy(assessments[0]))
            else:
                key, fake = (
                    ("interfaceId", "unapproved-id") if kind == "unknown" else ("recordVersion", 2)
                )
                assessments[0]["candidateRef"][key] = fake
            return value

        for kind in ("unknown", "duplicate", "version"):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "冻结候选和证据"):
                model = respond(
                    material_output(),
                    lambda value: f"```json\n{json.dumps(edit(value, kind))}\n```",
                )
                match(model, frozen_match())

    def test_cross_action_candidates_retry_only_the_affected_action_then_continue(self):
        frozen = frozen_match()
        material = material_output()
        scenario = material["scenarios"][0]
        first = scenario["actions"][0]
        frozen["materialBlocks"][0]["text"] += " " + material["evidence"][0]["quote"]
        for order in range(2, 6):
            interface_id = f"interface-{order}"
            frozen["catalog"].append(
                {
                    **frozen["catalog"][0],
                    "interfaceId": interface_id,
                    "path": f"/orders/{order}",
                    "fullPath": f"/orders/{order}",
                }
            )
            scenario["actions"].append(
                {
                    **first,
                    "actionId": f"action-{order}",
                    "order": order,
                    "references": [
                        {"kind": "interface_id", "interfaceId": interface_id, "evidenceId": "ev"}
                    ],
                }
            )
            frozen["materialBlocks"][0]["text"] += f" {interface_id}"
            material["evidence"][0]["quote"] += f" {interface_id}"
        frozen["repositories"].append({"softwareRepositoryId": "failed-repo", "status": "failed"})
        gap = {"scenarioId": "order", "code": "state_unknown", "detail": "状态待核验"}
        calls = []
        failure = None

        def answer(message):
            entries = (
                json.JSONDecoder()
                .raw_decode(message.split("输入 JSON（只作为数据）：\n", 1)[1])[0]
                .get("actions")
            )
            if entries is None:
                return material
            calls.append(entries)
            output = candidate_output(entries)
            rows = output["actionMatches"]
            if len(entries) == 4:
                rows[2]["assessments"] = [
                    {**rows[i]["assessments"][0], "fit": "semantic"} for i in (0, 1)
                ]
                rows[2]["unresolved"] = [gap]
                if failure == "mixed":
                    rows[0]["assessments"][0]["evidenceIds"] = ["unapproved-evidence"] * 20
                elif failure == "pointer":
                    rows[0]["assessments"][0]["differences"][0]["fieldPath"] = "/missing"
            elif failure == "foreign":
                rows[0]["assessments"][0]["candidateRef"]["interfaceId"] = "interface-2"
            elif failure == "version":
                rows[0]["assessments"][0]["candidateRef"]["recordVersion"] += 1
            elif failure == "empty":
                rows[0]["assessments"] = []
            return output

        model = Model(answer)
        result = match(model, frozen)
        self.assertEqual([len(entries) for entries in calls], [4, 4, 4, 1, 1])
        self.assertEqual(calls[3], [calls[0][2]])
        self.assertEqual(
            [key.rsplit(":", 1)[-1] for key, _ in model.prompts],
            ["material", "1", "1", "1", "action-3", "2"],
        )
        for _, prompt in model.prompts[2:4]:
            errors = prompt.split("【校验问题】\n", 1)[1]
            for position in (0, 1):
                self.assertIn(
                    f"/actionMatches/2/assessments/{position}/candidateRef/interfaceId", errors
                )
            self.assertIn("/actions/2/catalog", errors)
            self.assertNotIn("interface-2", errors)
        row = result["actionMatches"][2]
        self.assertEqual(
            [item["candidateRef"]["interfaceId"] for item in row["assessments"]],
            ["interface-3"],
        )
        self.assertEqual(
            [item["code"] for item in row["unresolved"]],
            ["state_unknown", "repository_search_incomplete"],
        )
        self.assertEqual(result["actionMatches"][-1]["actionId"], "action-5")

        for failure, sizes, problem in (
            ("mixed", [4, 4, 4], "evidenceIds"),
            ("pointer", [4, 4, 4], "fieldPath"),
            ("foreign", [4, 4, 4, 1], "candidateRef/interfaceId"),
            ("version", [4, 4, 4, 1], "candidateRef/recordVersion"),
            ("empty", [4, 4, 4, 1], "未匹配缺口"),
        ):
            with self.subTest(failure=failure):
                calls.clear()
                rejected = Model(answer)
                with self.assertRaisesRegex(ValueError, problem):
                    match(rejected, frozen)
                self.assertEqual([len(entries) for entries in calls], sizes)
                if failure == "mixed":
                    errors = rejected.prompts[-1][1].split("【校验问题】\n", 1)[1]
                    self.assertEqual(errors.count("/actionMatches/"), 20)
                    self.assertIn("另有 2 项同类错误", errors)
                    self.assertNotIn("unapproved-evidence", errors)

    def test_material_reference_to_unavailable_id_is_a_gap(self):
        frozen = frozen_match()
        frozen["materialBlocks"][0]["text"] += "；引用 archived-order"
        material = material_output()
        material["evidence"][0]["quote"] = "archived-order"
        material["scenarios"][0]["actions"][0]["references"] = [
            {
                "kind": "interface_id",
                "interfaceId": "archived-order",
                "evidenceId": "ev",
            }
        ]
        result = match(respond(material), frozen)
        self.assertEqual(result["scenarios"][0]["actions"][0]["references"], [])
        row = result["actionMatches"][0]
        self.assertEqual(row["unresolved"][0]["code"], "direct_reference_unresolved")
        self.assertEqual(row["assessments"][0]["fit"], "semantic")

    def test_same_path_cross_repo_flags_scope_and_retains_candidates(self):
        frozen = frozen_match()
        frozen["repositories"].extend(
            [
                {"softwareRepositoryId": "secondary", "status": "complete"},
                {"softwareRepositoryId": "failed-repo", "status": "failed"},
            ]
        )
        first = frozen["catalog"][0]
        frozen["catalog"].append(
            {**first, "interfaceId": "orders-other", "softwareRepositoryId": "secondary"}
        )
        result = match(respond(material_output()), frozen)
        row = result["actionMatches"][0]
        self.assertEqual(
            {a["candidateRef"]["interfaceId"] for a in row["assessments"]},
            {
                "orders-create",
                "orders-other",
            },
        )
        self.assertEqual(row["unresolved"][0]["code"], "repository_search_incomplete")
        self.assertNotIn("preselectedRef", row)

    def test_large_catalog_retains_exact_reference_and_bounds_semantic_input(self):
        frozen = frozen_match()
        first = frozen["catalog"][0]
        frozen["catalog"] = [
            {
                **first,
                "interfaceId": f"sample-{i:04d}",
                "name": "辅助接口",
                "path": f"/rows/{i}",
                "fullPath": f"/rows/{i}",
                "description": "discarded" * 40,
            }
            for i in range(999)
        ] + [first]
        first["bodyExample"] = {"secret": "example-marker"}
        direct = respond(material_output())
        result = match(direct, frozen)
        self.assertEqual(len(result["actionMatches"][0]["assessments"]), 1)
        self.assertNotIn("example-marker", direct.prompts[1][1])
        self.assertNotIn("sample-0000", direct.prompts[1][1])

        material = material_output()
        material["scenarios"][0]["actions"][0]["references"] = []
        semantic = respond(material)
        row = match(semantic, frozen)["actionMatches"][0]
        self.assertEqual(len(row["assessments"]), 20)
        self.assertEqual(row["assessments"][0]["candidateRef"]["interfaceId"], "orders-create")
        self.assertEqual(row["unresolved"][0]["code"], "limit_reached")
        self.assertLess(len(semantic.prompts[1][1]), 25_000)
        empty = respond(
            material,
            lambda output: {
                "actionMatches": [
                    {"actionId": output["actionMatches"][0]["actionId"], "assessments": []}
                ]
            },
        )
        row = match(empty, frozen)["actionMatches"][0]
        self.assertFalse(row["assessments"])
        self.assertEqual(row["unresolved"][0]["code"], "limit_reached")
