"""Regression tests for condition ownership, step binding and semantic rechecks."""

import json
import unittest
from unittest.mock import AsyncMock

from testing_agent_ai_worker.tasks.functional_case_generate.case_planning import target_check
from testing_agent_ai_worker.tasks.functional_case_generate.detailed_batches import (
    run_functional_detailed_case_batches,
)
from testing_agent_ai_worker.tasks.functional_case_generate.step_evidence import (
    build_evidence,
)
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .fixtures import analysis, case, material, traceable_points


def assertion(key, action, expected):
    return dict(
        id=key,
        check=action + expected,
        materialBlockIds=["B1"],
        pointId="P1",
    )


def checks():
    return [
        assertion("P1.a1", "录入最大数量", "可输入"),
        assertion("P1.a2", "提交", "提交成功"),
        assertion("P1.a3", "重开", "数量不变"),
    ]


def inventory_case():
    return dict(
        case("更新库存"),
        generationTargetId="P1",
        test_steps=["1. 输入允许的最大值", "2. 保存调整", "3. 重新打开明细"],
        expected_results=["1. 输入框显示该值", "2. 已保存", "3. 数量等于提交值"],
        assertionSteps={"P1.a1": 1, "P1.a2": 2, "P1.a3": 3},
    )


class EvidenceTests(unittest.IsolatedAsyncioTestCase):
    def test_requires_all_steps_in_the_owning_target(self):
        verify = target_check([dict(id="P1", assertions=checks()), dict(id="P2")], "登录")
        other = dict(case("其他"), generationTargetId="P2")
        good = inventory_case()
        verify({"cases": [good, other]})
        for value in (0, -1, True, "1", 4):
            with self.subTest(value=value), self.assertRaises(ModelContractError):
                verify(
                    {
                        "cases": [
                            {**good, "assertionSteps": {"P1.a1": 1, "P1.a2": value, "P1.a3": 3}},
                            other,
                        ]
                    }
                )
        for second in (other, {**other, "assertionSteps": {"P1.a2": 1}}):
            with self.assertRaises(ModelContractError):
                verify({"cases": [{**good, "assertionSteps": {"P1.a1": 1, "P1.a3": 3}}, second]})

    def test_excluded_and_historical_never_fabricate_steps(self):
        goals = checks()[:2]
        goals[0].update(exclusionReason="超出范围")
        history = [
            {
                "caseId": "H1",
                "decision": "reuse",
                "coveredAssertionIds": ["P1.a2"],
                "pointRefs": [{"stage": "case_names", "pointId": "P1"}],
            }
        ]
        rows = build_evidence(goals, [], history, [])
        self.assertEqual([r["status"] for r in rows], ["excluded", "historical"])
        self.assertFalse(any(r["evidence"] for r in rows))
        with self.assertRaises(ModelContractError):
            build_evidence(goals, [], [], [])

    async def test_unverified_save_is_repaired_and_renumbered_before_publication(self):
        artifact = traceable_points()
        artifact["testPoints"][0]["assertions"] = [
            {k: v for k, v in a.items() if k != "pointId"} for a in checks()
        ]
        audits = []

        async def respond(prompt, *, session_key):
            if session_key.endswith(":case_planning"):
                return json.dumps(
                    {
                        "groups": [
                            dict(pointIds=["P1"], module="登录", findingId=None, reason="单组")
                        ]
                    }
                )
            row = inventory_case()
            if ":module:" in session_key:
                self.assertIn("P1.a2", prompt)
                for text in ("待定正文", "待定描述", "unconfirmedBlockIds", "unconfirmed"):
                    self.assertIn(text, prompt)
                row["assertionSteps"]["P1.a2"] = 1
                return json.dumps({"cases": [row]})
            if ":evidence_review:" in session_key:
                audits.append(prompt)
                self.assertIn("mtx-review-functional-test-cases", prompt)
                verified = ["P1.a1", "P1.a3"]
                if len(audits) > 1:
                    self.assertIn("P1.a2 未通过步骤核对", prompt)
                    verified.append("P1.a2")
                return json.dumps(
                    {"issues": [], "verifiedAssertions": verified, "triggerSteps": [1]}
                )
            self.assertIn("P1.a2 未通过步骤核对", prompt)
            row["test_steps"] = ["1. 输入最大值", "2. 点击预览", "3. 确认提交", "4. 重开"]
            row["expected_results"] = ["1. 可输入", "2. 预览显示该值", "3. 已保存", "4. 数量一致"]
            row["assertionSteps"] = {"P1.a1": 1, "P1.a2": 3, "P1.a3": 4}
            return json.dumps({"cases": [row]})

        def factory(**_):
            bot = AsyncMock()
            bot.__aenter__.return_value = bot
            bot.run.side_effect = respond
            return bot

        result = json.loads(
            await run_functional_detailed_case_batches(
                source_text=json.dumps(
                    {
                        **material(),
                        "materialBlocks": [
                            {"id": "B1", "content": {"text": "可保存"}},
                            {"id": "U", "content": {"text": "待定正文"}},
                        ],
                        "functions": [
                            dict(
                                sections=[
                                    dict(
                                        items=[
                                            dict(
                                                status="unconfirmed",
                                                text="待定描述",
                                                materialBlockIds=["U"],
                                            )
                                        ]
                                    )
                                ]
                            )
                        ],
                    }
                ),
                requirement_analysis_json=json.dumps(analysis()),
                case_names_json=json.dumps(artifact),
                session_key="run",
                skill_name="cases",
                from_config=factory,
            )
        )
        self.assertEqual(result["pendingConfirmations"], [{"blockId": "U", "items": ["待定描述"]}])
        self.assertEqual(len(audits), 2)
        self.assertEqual(
            result["assertionEvidence"][1]["evidence"],
            [
                dict(
                    caseId=result["cases"][0]["case_id"],
                    step=3,
                    stepId="S3",
                    action="3. 确认提交",
                    expected="3. 已保存",
                )
            ],
        )
        self.assertNotIn("assertionSteps", result["cases"][0])
        self.assertEqual(result["assertionEvidence"][1]["status"], "mapped")
        self.assertNotIn("reviewIssues", result)


class StableStepTests(unittest.TestCase):
    def test_generated_step_ids_are_optional_but_must_be_unique_and_complete(self):
        from pydantic import ValidationError

        from testing_agent_ai_worker.tasks.functional_case_generate.contracts import GeneratedCase

        self.assertNotIn("stepIds", GeneratedCase.model_validate(inventory_case()).model_dump())
        for ids in (None, [], ["a"], ["a", "b", "a"], ["a", "b", " "]):
            with self.assertRaises(ValidationError):
                GeneratedCase.model_validate(dict(inventory_case(), stepIds=ids))

    def test_step_identity_is_preserved_or_allocated(self):
        for ids in (None, ["a", "c", "b"]):
            case_row = dict(
                inventory_case(),
                case_id="C1",
                sourcePoints=[dict(stage="case_names", pointId="P1")],
            )
            if ids:
                case_row["stepIds"] = ids
            evidence = build_evidence(checks(), [case_row], [], [])
            self.assertEqual(case_row["stepIds"], ids or ["S1", "S2", "S3"])
            self.assertEqual(
                [row["evidence"][0]["stepId"] for row in evidence], case_row["stepIds"]
            )
        for ids in (["s"], ["a", "b", "a"], ["a", "b", " "]):
            with self.assertRaises(ModelContractError):
                build_evidence([], [dict(inventory_case(), stepIds=ids)], [], [])
