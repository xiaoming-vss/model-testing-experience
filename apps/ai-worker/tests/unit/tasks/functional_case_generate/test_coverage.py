"""Coverage regression examples use independent operations on unrelated products."""

import json
import tempfile
import unittest
from pathlib import Path

from testing_agent_ai_worker.tasks.functional_case_generate.case_review import _in_scope
from testing_agent_ai_worker.tasks.functional_case_generate.coverage import (
    account_for_goals,
    build_inventory,
    preserve_unaffected,
)
from testing_agent_ai_worker.tasks.functional_case_generate.traceable_review import (
    generate_traceable_points,
)
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .fixtures import analysis, material, traceable_modules


class CoverageTests(unittest.IsolatedAsyncioTestCase):
    async def test_unknown_source_is_repaired_before_dispatch(self):
        calls = []

        async def produce(phase, prompt):
            calls.append(prompt)
            return json.dumps(
                {
                    "goals": [
                        {
                            "context": "订阅已暂停",
                            "checks": [
                                {"action": "恢复", "expected": "订阅有效"},
                                {"action": "重新打开", "expected": "已恢复"},
                            ],
                            "materialBlockIds": ["bad" if len(calls) == 1 else "B1"],
                        }
                    ]
                }
            )

        goals = await build_inventory("check", material(), analysis(), produce)
        self.assertEqual(len(calls), 3)
        self.assertEqual([g["action"] for g in goals.values()], ["恢复", "重新打开"])
        self.assertEqual(goals["G1"]["materialBlockIds"], ["B1"])

    def test_exclusion_and_missing_are_distinct(self):
        goals = {
            f"G{i}": {
                "context": "会员",
                "action": goal,
                "expected": "成功",
                "materialBlockIds": ["B1"],
            }
            for i, goal in enumerate(["恢复订阅", "导出账单", "批量操作"], 1)
        }
        output = {"matches": {"G1": ["S1"], "G2": []}, "excluded": {"G3": "本期明确排除批量操作"}}
        findings = account_for_goals(output, goals, [{"id": "S1"}])
        self.assertEqual([i["issue"] for i in findings], ["未覆盖：会员 / 导出账单 / 成功"])
        self.assertEqual(findings[0]["materialBlockIds"], ["B1"])
        self.assertIsNone(findings[0]["targetId"])

    def test_omission_double_disposition_and_stale_witness_fail(self):
        for matches, excluded in [
            ({}, {}),
            ({"G1": []}, {"G1": "排除"}),
            ({"G1": ["gone"]}, {}),
            ({"G1": ["P1", "P1"]}, {}),
        ]:
            with self.subTest(matches=matches), self.assertRaises(ModelContractError):
                account_for_goals(
                    {"matches": matches, "excluded": excluded}, {"G1": {}}, [{"id": "P1"}]
                )

    def test_correction_cannot_discard_unrelated_points_or_reassign_ids(self):
        before = {
            "testPoints": [
                {"id": "X", "module": "账户", "name": "【账户】验证锁定账户"},
                {"id": "Y", "module": "账户", "name": "【账户】验证解除锁定"},
            ]
        }
        for entries in [[], [{"id": "Y", "module": "账户", "name": "【账户】验证锁定账户"}]]:
            with self.assertRaises(ModelContractError):
                preserve_unaffected(
                    before, {"testPoints": entries}, [{"targetId": "X", "kind": "unsupported"}]
                )
        preserve_unaffected(
            before,
            {"testPoints": before["testPoints"][1:]},
            [{"targetId": "X", "kind": "unsupported"}],
        )

    def test_classification_allows_only_known_label_and_identical_body(self):
        first = {"id": "p1", "name": "【计划】验证期限", "module": "计划"}
        second = {
            "id": "p2",
            "name": "【项目计划】验证工期",
            "module": "项目计划",
            "riskIds": ["A"],
        }
        old = {"testPoints": [first, second]}
        new = {**second, "module": "计划", "name": "【计划】验证工期"}
        issues = [
            {
                "kind": "classification",
                "targetId": "p1",
                "issue": "项目计划与计划同义",
                "suggestion": "合并",
            }
        ]
        preserve_unaffected(old, {"testPoints": [first, new]}, issues)
        for change in (
            {"riskIds": []},
            {"name": "【计划】验证费用"},
            {"module": "新模块", "name": "【新模块】验证工期"},
        ):
            with self.assertRaises(ModelContractError):
                preserve_unaffected(old, {"testPoints": [first, {**new, **change}]}, issues)

    def test_global_review_needs_two_modules_and_incremental_needs_changed_target(self):
        inputs = {
            "reviewScope": "global",
            "targets": [{"id": k, "module": m} for k, m in zip("123", ["订单", "订单", "库存"])],
            "cases": [
                {"generationTargetId": k, "case_id": k, "sourcePoints": [{"pointId": "p" + k}]}
                for k in "123"
            ],
        }
        local = {"caseIds": ["1", "2"], "testPointIds": []}
        cross = {"caseIds": ["1"], "testPointIds": ["p3"]}
        self.assertFalse(_in_scope(local, inputs))
        self.assertTrue(_in_scope(cross, inputs))
        inputs["changedTargetIds"] = ["2"]
        self.assertFalse(_in_scope(cross, inputs))
        self.assertTrue(_in_scope(local, {**inputs, "reviewScope": "module"}))

    async def test_missing_goal_drives_correction_then_requires_a_current_witness(self):
        goals = {
            "G1": {
                "context": "会员",
                "action": "暂停订阅",
                "expected": "已暂停",
                "materialBlockIds": ["B1"],
            },
            "G2": {
                "context": "会员",
                "action": "恢复订阅",
                "expected": "已恢复",
                "materialBlockIds": ["B1"],
            },
        }
        seen = []

        async def generate(prompt, phase):
            seen.append(phase)
            if phase == "generate":
                before = traceable_modules("订阅")
                before["testPoints"][0]["name"] = "【订阅】验证暂停订阅"
                return json.dumps(before)
            if phase == "correct-0":
                self.assertIn("未覆盖：会员 / 恢复订阅", prompt)
                updated = traceable_modules("订阅", "续订")
                updated["testPoints"][0]["name"] = "【订阅】验证暂停订阅"
                updated["testPoints"][1]["name"] = "【续订】验证恢复订阅"
                return json.dumps(updated)
            if "coverage" in phase:
                return json.dumps(
                    {
                        "issues": [],
                        "matches": {
                            "G1": ["P1"],
                            "G2": [] if phase.startswith("audit-0-") else ["P2"],
                        },
                        "excluded": {},
                    }
                )
            return '{"issues":[]}'

        with tempfile.TemporaryDirectory() as tmp:
            rules = Path(tmp) / "skills/points/references"
            rules.mkdir(parents=True)
            for name in ("design-audit.md", "independent-review.md"):
                (rules / name).write_text("review")
            result = json.loads(
                await generate_traceable_points(
                    generation_input="generate",
                    material=material(),
                    scope=analysis(),
                    workspace=tmp,
                    generate=generate,
                    skill_name="points",
                    goals=goals,
                )
            )
        self.assertEqual(result["reviewStatus"], "independent_reviewed")
        self.assertEqual(len(result["testPoints"]), 2)
        self.assertEqual(sum("coverage" in phase for phase in seen), 2)
        self.assertNotIn("matches", result)
