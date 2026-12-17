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
    refine_evidence,
)
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .fixtures import analysis, case, material, traceable_points


def criterion(key, action, expected):
    return dict(
        id=key,
        context="调整库存",
        action=action,
        expected=expected,
        materialBlockIds=["B1"],
        pointIds=["P1"],
    )


def checks():
    return [
        criterion("G1", "录入最大数量", "可输入"),
        criterion("G2", "提交", "提交成功"),
        criterion("G3", "重开", "数量不变"),
    ]


def inventory_case():
    return dict(
        case("更新库存"),
        generationTargetId="P1",
        test_steps=["1. 输入允许的最大值", "2. 保存调整", "3. 重新打开明细"],
        expected_results=["1. 输入框显示该值", "2. 已保存", "3. 数量等于提交值"],
        criterionSteps={"G1": 1, "G2": 2, "G3": 3},
    )


class EvidenceTests(unittest.IsolatedAsyncioTestCase):
    def test_requires_all_steps_in_the_owning_target(self):
        verify = target_check([dict(id="P1", criteria=checks()), dict(id="P2")], "登录")
        other = dict(case("其他"), generationTargetId="P2")
        good = inventory_case()
        verify({"cases": [good, other]})
        for value in (0, -1, True, "1", 4):
            with self.subTest(value=value), self.assertRaises(ModelContractError):
                verify(
                    {"cases": [{**good, "criterionSteps": {"G1": 1, "G2": value, "G3": 3}}, other]}
                )
        for second in (other, {**other, "criterionSteps": {"G2": 1}}):
            with self.assertRaises(ModelContractError):
                verify({"cases": [{**good, "criterionSteps": {"G1": 1, "G3": 3}}, second]})

    def test_excluded_and_historical_never_fabricate_steps(self):
        goals = checks()[:2]
        goals[0].update(pointIds=[], exclusionReason="超出范围")
        history = [{"caseId": "H1", "pointRefs": [{"stage": "case_names", "pointId": "P1"}]}]
        rows = build_evidence(goals, [], history, [])
        self.assertEqual([r["status"] for r in rows], ["excluded", "historical"])
        self.assertFalse(any(r["evidence"] for r in rows))
        with self.assertRaises(ModelContractError):
            build_evidence(goals, [], [], [])

    async def test_unverified_save_is_repaired_and_renumbered_before_publication(self):
        artifact = traceable_points()
        artifact["acceptanceCriteria"] = checks()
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
            if ":assertions:" in session_key:
                if "逐点核对最终执行路径" in prompt:
                    return json.dumps({"verified": ["P1"], "gaps": {}})
                if "逐步核对需求依据" in prompt:
                    return json.dumps(
                        {
                            "sources": {f"C1.{n}": ["B1"] for n in range(1, 5)},
                            "changes": {},
                            "assertions": {
                                "unchanged": ["L1", "L2", "L3"],
                                "revised": {},
                                "unresolved": {},
                            },
                        }
                    )
                self.fail("简单归属不应再次单独发起判据核对")
            row = inventory_case()
            if ":module:" in session_key:
                self.assertIn("G2", prompt)
                row["criterionSteps"]["G2"] = 1
                return json.dumps({"cases": [row]})
            if ":evidence_review:" in session_key:
                audits.append(prompt)
                verified = ["G1", "G3"] if len(audits) == 1 else ["G1", "G2", "G3"]
                return json.dumps({"issues": [], "verifiedCriteria": verified, "triggerSteps": [1]})
            self.assertIn("G2 未通过步骤核对", prompt)
            row["test_steps"] = ["1. 输入最大值", "2. 点击预览", "3. 确认提交", "4. 重开"]
            row["expected_results"] = ["1. 可输入", "2. 预览显示该值", "3. 已保存", "4. 数量一致"]
            row["criterionSteps"] = {"G1": 1, "G2": 3, "G3": 4}
            return json.dumps({"cases": [row]})

        def factory(**_):
            bot = AsyncMock()
            bot.__aenter__.return_value = bot
            bot.run.side_effect = respond
            return bot

        result = json.loads(
            await run_functional_detailed_case_batches(
                source_text=json.dumps(
                    {**material(), "materialBlocks": [{"id": "B1", "content": {"text": "可保存"}}]}
                ),
                requirement_analysis_json=json.dumps(analysis()),
                case_names_json=json.dumps(artifact),
                session_key="run",
                skill_name="cases",
                from_config=factory,
            )
        )
        self.assertEqual(len(audits), 2)
        self.assertEqual(
            result["acceptanceEvidence"][1]["evidence"],
            [
                dict(
                    caseId=result["cases"][0]["case_id"],
                    assertionId="G2.1",
                    assertion="提交成功",
                    step=3,
                    action="3. 确认提交",
                    expected="3. 已保存",
                )
            ],
        )
        self.assertNotIn("criterionSteps", result["cases"][0])
        self.assertNotIn("reviewIssues", result)

    async def test_split_assertions_resolve_actual_steps_and_flag_gaps(self):
        rows = [dict(g, evidence=[{"caseId": "A", "step": 1}], status="mapped") for g in checks()]

        async def judge(prompt, index):
            return json.dumps(
                {
                    "unchanged": ["L1"],
                    "revised": {
                        "L2": [
                            {"step": 2, "assertion": "受理调整"},
                            {"step": 3, "assertion": "保存值未变化"},
                        ]
                    },
                    "unresolved": {"L3": "缺少对照值"},
                }
            )

        await refine_evidence(rows, [dict(inventory_case(), case_id="A")], judge)
        self.assertEqual([p["assertionId"] for p in rows[1]["evidence"]], ["G2.1", "G2.2"])
        self.assertEqual(rows[1]["evidence"][1]["expected"], "3. 数量等于提交值")
        self.assertEqual(rows[2]["status"], "needs_review")
        self.assertEqual(rows[2]["evidence"][0]["reviewReason"], "缺少对照值")
