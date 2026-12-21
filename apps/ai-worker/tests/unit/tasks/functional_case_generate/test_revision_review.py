"""A user revision gets a single independent check of changed paths only."""

import json
import unittest
from unittest.mock import AsyncMock

from testing_agent_ai_worker.tasks.functional_case_generate.detailed_batches import (
    run_functional_detailed_case_batches,
)

from .fixtures import analysis, case, material, traceable_modules


def finding(ids, text):
    return dict(
        kind="unmet_target",
        caseIds=ids,
        testPointIds=[],
        issue=text,
        impact="影响",
        suggestion="核对",
        materialBlockIds=[],
        testObjectIds=[],
        impactAreaIds=[],
        riskIds=[],
        materialQuestionIds=[],
        scopeQuestionIds=[],
    )


class RevisionReviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_changed_only_recheck_and_deleted_owner_exclusion(self):
        await self.run_revision(change_text=True)

    async def test_rebinding_only_also_requires_review(self):
        await self.run_revision(change_text=False)

    async def run_revision(self, *, change_text):
        points = traceable_modules("登录", "支付", "注销")
        previous = dict(
            cases=[],
            acceptanceEvidence=[],
            reviewIssues=[
                finding(["a"], "旧意见"),
                finding(["b"], "未变"),
                finding(["c"], "已删"),
                finding(["a", "b"], "跨模块"),
            ],
        )
        goals = []
        for i, (key, module) in enumerate(zip("abc", ["登录", "支付", "注销"], strict=True), 1):
            point = f"P{i}"
            goal = dict(
                id=f"G{i}",
                pointIds=[point],
                materialBlockIds=["B1"],
                context=module,
                action="提交",
                expected="成功",
            )
            goals.append(goal)
            previous["cases"].append(
                dict(
                    case(module, module),
                    case_id=key,
                    sourcePoints=[dict(stage="case_names", pointId=point)],
                    stepIds=["stable"],
                )
            )
            if key == "a" and not change_text:
                previous["cases"][-1].update(
                    test_steps=["1. 登录", "2. 提交"],
                    expected_results=["1. 登录成功", "2. 提交成功"],
                    stepIds=["stable", "second"],
                )
            previous["acceptanceEvidence"].append(
                dict(goal, status="needs_review", evidence=[dict(caseId=key, step=1)])
            )
        points["acceptanceCriteria"] = goals
        audits = []

        async def answer(prompt, *, session_key):
            if ":module:" in session_key:
                module = prompt.split("【程序分派的模块】\n")[-1].splitlines()[0]
                if module == "注销":
                    return json.dumps(
                        dict(cases=[], removedCases=[dict(caseId="c", reason="不在本期范围")])
                    )
                row = case(module, module)
                row["criterionSteps"] = {"G1" if module == "登录" else "G2": 1}
                if module == "登录":
                    if change_text:
                        row["expected_results"] = ["1. 新预期"]
                    else:
                        row.update(
                            test_steps=["1. 登录", "2. 提交"],
                            expected_results=["1. 登录成功", "2. 提交成功"],
                            criterionSteps={"G1": 2},
                        )
                return json.dumps(dict(cases=[row]))
            self.assertIn(":evidence_review:", session_key)
            data = json.JSONDecoder().raw_decode(prompt[prompt.index('{"material":') :])[0]
            audits.append(data)
            return json.dumps(
                dict(
                    issues=[finding(["a"], "复核仍未通过")],
                    verifiedCriteria=["G1"],
                    triggerSteps=[1],
                )
            )

        def factory(**_):
            bot = AsyncMock()
            bot.__aenter__.return_value = bot
            bot.run.side_effect = answer
            return bot

        result = json.loads(
            await run_functional_detailed_case_batches(
                source_text=json.dumps(material()),
                requirement_analysis_json=json.dumps(analysis()),
                case_names_json=json.dumps(points),
                current_cases_json=json.dumps(previous),
                session_key="run",
                skill_name="cases",
                revision_instruction="更新登录预期，删除注销",
                from_config=factory,
            )
        )
        self.assertEqual(len(audits), 1)
        self.assertEqual(audits[0]["mode"], "recheck")
        self.assertEqual([r["case_id"] for r in audits[0]["cases"]], ["a"])
        self.assertEqual([i["issue"] for i in audits[0]["previousIssues"]], ["旧意见"])
        self.assertEqual(
            [i["issue"] for i in result["reviewIssues"]], ["未变", "跨模块", "复核仍未通过"]
        )
        self.assertEqual(
            [r["status"] for r in result["acceptanceEvidence"]],
            ["needs_review", "needs_review", "excluded"],
        )
        self.assertEqual(result["cases"][1]["stepIds"], ["stable"])
        if not change_text:
            self.assertEqual(result["acceptanceEvidence"][0]["evidence"][0]["stepId"], "second")
        self.assertIn("不在本期范围", result["acceptanceEvidence"][2]["exclusionReason"])
