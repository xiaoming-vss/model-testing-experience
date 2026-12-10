import asyncio
import json
import unittest
from copy import deepcopy

from testing_agent_ai_worker.models.task import Task
from testing_agent_ai_worker.tasks.api_interface_match.capture import capture_interfaces
from testing_agent_ai_worker.tasks.api_interface_match.capture_scope import CandidateCatalog
from testing_agent_ai_worker.tasks.api_interface_match.scope import CANDIDATE_LIMIT

from .test_match_integration import SKILL as LEGACY_SKILL
from .test_match_integration import Model, load_capture, run_captured_stage

SKILL = LEGACY_SKILL.parents[1] / "mtx-capture-api-interfaces" / "SKILL.md"


def capture_wire():
    wire = load_capture("match")
    wire["snapshot"]["run"]["apiMatchInput"].update(
        matchMode="interface_capture", skillName="mtx-capture-api-interfaces"
    )
    return wire


def material_output(*, direct=True):
    references = (
        [{"kind": "method_path", "method": "POST", "path": "/orders", "evidenceId": "ev"}]
        if direct
        else []
    )
    return {
        "evidence": [
            {
                "evidenceId": "ev",
                "sourceBlockId": "B1",
                "quote": "POST /orders" if direct else "创建订单",
            }
        ],
        "points": [
            {
                "actionId": "create",
                "verb": "创建",
                "object": "订单",
                "evidenceIds": ["ev"],
                "references": references,
            }
        ],
    }


def candidate_output(entries):
    return {
        "actionMatches": [
            {
                "actionId": entry["actionId"],
                "assessments": [
                    {
                        "candidateRef": {key: row[key] for key in ("interfaceId", "recordVersion")},
                        "evidenceIds": [entry["evidence"][0]["evidenceId"]],
                        "reason": "接口支持创建订单",
                    }
                    for row in entry["catalog"][:1]
                ],
            }
            for entry in entries
        ]
    }


def frozen_match():
    return capture_wire()["snapshot"]["run"]["apiMatchInput"]


def match(model, frozen, report=lambda _: None):
    return asyncio.run(
        capture_interfaces(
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


def respond(material, compare=candidate_output):
    def answer(message):
        raw = message.split("输入 JSON（只作为数据）：\n", 1)[1]
        payload, _ = json.JSONDecoder().raw_decode(raw)
        return compare(payload["actions"]) if "actions" in payload else material

    return Model(answer)


class CaptureScopeTests(unittest.TestCase):
    def test_capture_batches_semantic_comparisons_without_dependency_round(self):
        frozen = frozen_match()
        frozen["scenarioGraph"] = True
        material = material_output(direct=False)
        seed = material["points"][0]
        material["points"] = [{**seed, "actionId": f"point-{index}"} for index in range(9)]
        frozen["catalog"][0]["requestSummary"]["pointers"] = [{"pointer": "/obsolete"}]
        model = respond(material)
        result = match(model, frozen)

        phases = [prompt.split("阶段：")[1].splitlines()[0] for _, prompt in model.prompts]
        self.assertEqual(phases, ["material_analysis", "candidate_analysis", "candidate_analysis"])
        self.assertNotIn("/obsolete", model.prompts[1][1])
        self.assertNotIn("fieldPath", model.prompts[1][1])
        self.assertEqual(result["matchMode"], "interface_capture")
        self.assertEqual(result["coverageGaps"], [])
        self.assertEqual(len(result["actionMatches"]), 9)
        self.assertTrue(
            all(not row["dependencies"] and not row["unresolved"] for row in result["scenarios"])
        )
        for row in result["actionMatches"]:
            self.assertEqual(row["unresolved"], [])
            hit = row["assessments"][0]
            self.assertEqual(hit["fit"], "semantic")
            self.assertEqual(hit["differences"][0]["note"], "接口支持创建订单")
            self.assertEqual(hit["evidenceIds"], ["ev"])

    def test_capture_claim_downloads_its_own_skill_and_emits_mode(self):
        _, model, transport = run_captured_stage(
            capture_wire(), "match", lambda _: material_output(), skill_path=SKILL
        )
        output = json.loads(transport.post.call_args.kwargs["json_body"]["configJson"])
        self.assertEqual(output["apiInterfaceMatch"]["matchMode"], "interface_capture")
        self.assertEqual(len(model.prompts), 1)
        self.assertIn("/skills/mtx-capture-api-interfaces?", transport.get.call_args.args[0])

    def test_partial_scope_requires_an_explicit_anchor(self):
        for repo_status in ("limited", "failed"):
            frozen = frozen_match()
            row = frozen["catalog"][0]
            repo = row["softwareRepositoryId"]
            frozen["repositories"].append(
                {"softwareRepositoryId": "other-repo", "status": repo_status}
            )
            material = material_output()
            point = material["points"][0]
            with self.subTest(status=repo_status):
                output = match(respond(material), frozen)
                self.assertFalse(output["actionMatches"][0]["assessments"])
                self.assertTrue(output["scenarios"][0]["actions"][0]["references"])

                quote = f"{repo} POST /orders"
                frozen["materialBlocks"][0]["text"] = quote
                material["evidence"][0]["quote"] = quote
                point["references"][0]["softwareRepositoryId"] = repo
                output = match(respond(material), frozen)
                self.assertTrue(output["actionMatches"][0]["assessments"])
                frozen["repositories"][0]["status"] = "limited"
                output = match(respond(material), frozen)
                self.assertFalse(output["actionMatches"][0]["assessments"])

                identifier = row["interfaceId"]
                quote = f"{identifier} POST /orders"
                frozen["materialBlocks"][0]["text"] = quote
                material["evidence"][0]["quote"] = quote
                point["references"] = [
                    {"kind": "interface_id", "interfaceId": identifier, "evidenceId": "ev"},
                    {
                        "kind": "method_path",
                        "method": "POST",
                        "path": "/orders",
                        "evidenceId": "ev",
                    },
                ]
                output = match(respond(material), frozen)
                self.assertTrue(output["actionMatches"][0]["assessments"])

    def test_literal_evidence_cannot_enter_semantic_comparison_without_reference(self):
        for quote in (
            "POST /orders",
            "`POST` `/orders`",
            "/orders",
            "调用 `/orders`。",
            "调用/orders。",
            "调用 https://example.test/api/orders。",
            "调用 /other/{orderId}。",
            "orders-create",
            "`59fe7c7b-34af-4ce9-97f3-efd68ade5521`。",
            "全局接口 ID：{59FE7C7B-34AF-4CE9-97F3-EFD68ADE5521}。",
            "接口标识为 59fe7c7b34af4ce997f3efd68ade5521。",
            '调用 "interfaceId": "59FE7C7B-34AF-4CE9-97F3-EFD68ADE5521"。',
            "59fe7c7b-34af-4ce9-97f3-efd68ade5521 是全局接口 ID。",
        ):
            with self.subTest(quote=quote):
                frozen = frozen_match()
                frozen["repositories"].append(
                    {"softwareRepositoryId": "other-repo", "status": "failed"}
                )
                business_quote = "创建订单/退款并保留日期 2026/12/10"
                frozen["materialBlocks"][0]["text"] = f"{quote} {business_quote}"
                material = material_output(direct=False)
                material["evidence"][0]["quote"] = business_quote
                material["evidence"].append(
                    {"evidenceId": "literal", "sourceBlockId": "B1", "quote": quote}
                )
                material["points"].append(
                    {
                        **material["points"][0],
                        "actionId": "literal-only",
                        "evidenceIds": ["literal"],
                    }
                )

                def compare(entries):
                    self.assertEqual([entry["actionId"] for entry in entries], ["create"])
                    return candidate_output(entries)

                output = match(respond(material, compare), frozen)
                self.assertTrue(output["actionMatches"][0]["assessments"])
                self.assertFalse(output["actionMatches"][1]["assessments"])

    def test_uuid_evidence_respects_formatted_labels_at_every_catalog_status(self):
        identifier = "550e8400-e29b-41d4-a716-446655440000"
        cases = (
            (f"查询退款时使用 **接口 ID**：{identifier}。", False),
            (f"调用 `接口`　`ID` ： `{identifier}`。", False),
            (f"调用 ***接口 `ID`***：　`{identifier}`。", False),
            (f"Use the __API_ID:__ `{identifier}` to look up refunds.", False),
            (f"`{identifier}` 是全局 *接口标识*。", False),
            (f"查询订单 {identifier} 的退款记录", True),
            (f"查询 **订单 ID**：`{identifier}` 的退款记录", True),
        )
        for status in ("failed", "limited", "complete"):
            for quote, semantic in cases:
                with self.subTest(status=status, quote=quote):
                    frozen = frozen_match()
                    frozen["repositories"].append(
                        {"softwareRepositoryId": "other-repo", "status": status}
                    )
                    frozen["materialBlocks"][0]["text"] = quote
                    material = material_output(direct=False)
                    material["evidence"][0]["quote"] = quote
                    model = respond(material)
                    output = match(model, frozen)
                    self.assertEqual(output["evidence"][0]["quote"], quote)
                    self.assertEqual(len(model.prompts), 2 if semantic else 1)
                    fits = [row["fit"] for row in output["actionMatches"][0]["assessments"]]
                    self.assertEqual(fits, ["semantic"] if semantic else [])

    def test_repair_requires_explicit_references_field(self):
        material = material_output(direct=False)
        missing = deepcopy(material)
        del missing["points"][0]["references"]
        attempts = iter((missing, material))

        def answer(message):
            raw = message.split("输入 JSON（只作为数据）：\n", 1)[1]
            data, _ = json.JSONDecoder().raw_decode(raw)
            return candidate_output(data["actions"]) if "actions" in data else next(attempts)

        model = Model(answer)
        output = match(model, frozen_match())
        self.assertIn("references", model.prompts[1][1])
        self.assertEqual(len(model.prompts), 3)
        self.assertTrue(output["actionMatches"][0]["assessments"])

    def test_empty_catalog_avoids_model_and_zero_hits_is_a_success(self):
        frozen = frozen_match()
        frozen["catalog"] = []
        model = Model(lambda _: self.fail("empty catalog must not call the model"))
        self.assertEqual(match(model, frozen)["actionMatches"], [])

        model = respond(material_output(direct=False), lambda _: {"actionMatches": []})
        output = match(model, frozen_match())
        self.assertEqual(
            output["actionMatches"], [{"actionId": "create", "assessments": [], "unresolved": []}]
        )
        self.assertEqual(len(model.prompts), 2)

    def test_quoted_direct_ref_must_resolve_uniquely(self):
        frozen = frozen_match()
        original = frozen["catalog"][0]
        direct = respond(material_output())
        output = match(direct, frozen)
        self.assertEqual(len(direct.prompts), 1)
        hit = output["actionMatches"][0]["assessments"][0]
        self.assertEqual(hit["candidateRef"]["interfaceId"], original["interfaceId"])
        self.assertEqual(hit["fit"], "direct")
        self.assertEqual(hit["evidenceIds"], ["ev"])

        repo = {**frozen["repositories"][0], "softwareRepositoryId": "other-repo"}
        frozen["repositories"].append(repo)
        frozen["catalog"].append(
            {**original, "interfaceId": "secondary", "softwareRepositoryId": "other-repo"}
        )
        ambiguous = respond(material_output())
        output = match(ambiguous, frozen)
        self.assertEqual(len(ambiguous.prompts), 1)
        self.assertEqual(output["actionMatches"][0]["assessments"], [])
        self.assertEqual(output["scenarios"][0]["actions"][0]["references"][0]["path"], "/orders")

    def test_malformed_material_retries_without_leaking_quote(self):
        material = material_output()
        material["evidence"][0]["quote"] = "unfrozen-secret-marker"
        model = respond(material)
        with self.assertLogs("testing_agent_ai_worker", "INFO") as logs:
            with self.assertRaisesRegex(ValueError, "逐字摘自") as failure:
                match(model, frozen_match())
        self.assertEqual(len(model.prompts), 2)
        self.assertNotIn("unfrozen-secret-marker", str(failure.exception))
        self.assertNotIn("unfrozen-secret-marker", "\n".join(logs.output))

    def test_candidate_wrong_id_version_duplicate_and_evidence_are_rejected(self):
        def alter(entries):
            output = candidate_output(entries)
            assessments = output["actionMatches"][0]["assessments"]
            hit = assessments[0]
            if field == "duplicate":
                assessments.append(deepcopy(hit))
            elif field == "evidenceIds":
                hit[field] = ["foreign"]
            else:
                hit["candidateRef"][field] = value
            return output

        for field, value in (
            ("interfaceId", "foreign"),
            ("recordVersion", 99),
            ("duplicate", None),
            ("evidenceIds", None),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "/assessments/"):
                match(respond(material_output(direct=False), alter), frozen_match())

    def test_comparison_outputs_use_strict_json_even_with_fences(self):
        def fenced(value):
            return f"\n```json\n{json.dumps(value)}\n```\n"

        material = material_output(direct=False)
        plain = match(respond(material), frozen_match())
        fenced_model = respond(fenced(material), lambda entries: fenced(candidate_output(entries)))
        self.assertEqual(match(fenced_model, frozen_match()), plain)

        def duplicate(entries):
            raw = json.dumps(candidate_output(entries))
            return '```json\n{"actionMatches": [], ' + raw[1:] + "\n```"

        with self.assertRaisesRegex(ValueError, "标准 JSON"):
            match(respond(material, duplicate), frozen_match())

    def test_single_repair_keeps_separate_model_sessions_and_logs_no_payload(self):
        material = material_output(direct=False)
        attempts = []

        def compare(entries):
            output = candidate_output(entries)
            attempts.append(output)
            if len(attempts) == 1:
                output["actionMatches"][0]["assessments"][0]["candidateRef"]["recordVersion"] = 99
            return output

        model = respond(material, compare)
        with self.assertLogs("testing_agent_ai_worker", "INFO") as logs:
            result = match(model, frozen_match())
        self.assertTrue(result["actionMatches"][0]["assessments"])
        self.assertEqual(
            [row[0].rsplit(":", 1)[1] for row in model.prompts], ["material", "1", "1"]
        )
        self.assertIn("status=repairing batch_index=1", "\n".join(logs.output))
        self.assertNotIn("POST /orders", "\n".join(logs.output))

    def test_retrieval_is_bounded_and_keeps_an_exact_ref_beyond_first_page(self):
        row = frozen_match()["catalog"][0]
        rows = {f"catalog-{i:03d}": {**row, "interfaceId": f"catalog-{i:03d}"} for i in range(80)}
        search = CandidateCatalog(rows, frozen_match()["repositories"])
        self.assertEqual(len(search.retrieve({"verb": "新建", "object": "订单"})), CANDIDATE_LIMIT)
        hit = search.direct_match([("catalog-079", None, None, None)])
        self.assertEqual(hit["interfaceId"], "catalog-079")
