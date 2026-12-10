import asyncio
import json
import unittest
from copy import deepcopy

from testing_agent_ai_worker.models.task import Task
from testing_agent_ai_worker.tasks.api_interface_match.executor import match_interfaces
from testing_agent_ai_worker.tasks.api_interface_match.scope import (
    CANDIDATE_LIMIT,
    CandidateCatalog,
)

from .test_match_integration import SKILL, Model, candidate_output, load_capture, material_output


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


def respond(material, compare=candidate_output):
    def answer(message):
        raw = message.split("输入 JSON（只作为数据）：\n", 1)[1]
        payload, _ = json.JSONDecoder().raw_decode(raw)
        return compare(payload["actions"]) if "actions" in payload else material

    return Model(answer)


class MatchScopeTests(unittest.TestCase):
    def test_pure_capture_replays_old_snapshot_and_batches_semantic_comparisons(self):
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
        search = CandidateCatalog(rows)
        self.assertEqual(len(search.retrieve({"verb": "新建", "object": "订单"})), CANDIDATE_LIMIT)
        hit = search.direct_match([("catalog-079", None, None, None)])
        self.assertEqual(hit["interfaceId"], "catalog-079")
