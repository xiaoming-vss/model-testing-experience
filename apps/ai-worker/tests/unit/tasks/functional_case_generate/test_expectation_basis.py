"""Ground repairs in the current material without losing existing evidence."""

import json
import unittest
from unittest.mock import AsyncMock

from testing_agent_ai_worker.tasks.functional_case_generate.expectation_basis import (
    check_expectations,
)
from testing_agent_ai_worker.tasks.functional_case_generate.validation import OutputValidationError

from .fixtures import case


class BasisTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.material = {
            "materialBlocks": [
                dict(id="B", content={"rows": [["允许提交"]]}),
                dict(id="X", content={"text": "立即完成"}),
            ]
        }
        self.c = dict(
            case(),
            case_id="id",
            sourcePoints=[dict(stage="case_names", pointId="P")],
            expected_results=["1. 立即完成"],
        )
        self.link = dict(
            caseId="id", step=1, action="1. 登录", expected="1. 立即完成", assertion="可提交"
        )
        self.row = dict(status="mapped", evidence=[self.link])
        self.data = dict(cases=[self.c], acceptanceEvidence=[self.row])
        self.audit = dict(
            sources={"C1.1": ["B"]},
            changes={"C1.1": dict(reason="超出范围", action="点击提交", expected="允许提交")},
        )

    async def run_check(self, quote="允许提交", verdict="apply", additional=None):
        review = dict(
            decisions={
                "C1.1": dict(
                    verdict=verdict,
                    reason="核对完成",
                    quote=quote,
                    additionalQuotes=additional or {},
                )
            }
        )
        judge = AsyncMock(side_effect=[json.dumps(self.audit), json.dumps(review)])
        await check_expectations(self.data, self.material, {}, judge)

    async def test_approved_bound_to_same_step(self):
        await self.run_check()
        self.assertEqual(self.c["expected_results"], ["1. 允许提交"])
        self.assertEqual(self.link["expected"], "1. 允许提交")
        self.assertEqual(self.link["action"], "1. 点击提交")
        self.assertEqual(self.link["assertion"], "可提交")

    async def test_entry_evidence_must_quote_its_actual_block(self):
        await self.run_check(additional={"X": "不存在的弹窗"})
        self.assertEqual(self.c["expected_results"], ["1. 立即完成"])
        self.assertEqual(self.row["status"], "needs_review")

    async def test_valid_supplement_only_with_original_quote(self):
        self.material["materialBlocks"].append(
            dict(id="UI", content=dict(description="页面有提交按钮"))
        )
        await self.run_check(additional={"UI": "提交按钮"})
        self.assertEqual(self.c["test_steps"], ["1. 点击提交"])

    async def test_other_block_cannot_authorize_edit(self):
        await self.run_check("立即完成")
        self.assertEqual(self.c["expected_results"], ["1. 立即完成"])
        self.assertEqual(self.row["status"], "needs_review")
        self.assertEqual(self.data["reviewIssues"][0]["materialBlockIds"], ["B"])

    async def test_no_source_even_for_supplement(self):
        self.data["acceptanceEvidence"] = []
        self.audit = dict(sources={"C1.1": []}, changes={})
        await self.run_check(None, "dismiss")
        self.assertEqual(self.data["reviewIssues"][0]["caseIds"], ["id"])

    async def test_dismissed_false_alarm(self):
        await self.run_check(None, "dismiss")
        self.assertNotIn("reviewIssues", self.data)
        self.assertEqual(self.row["status"], "mapped")

    async def test_invalid_references_and_omissions_fail_closed(self):
        for refs in ({}, {"C1.1": ["nonexistent"]}):
            self.audit["sources"] = refs
            with self.assertRaises(OutputValidationError):
                await check_expectations(
                    self.data, self.material, {}, AsyncMock(return_value=json.dumps(self.audit))
                )

    async def test_dense_batches_preserve_global_numbers_and_require_every_step(self):
        self.data["cases"] = [
            dict(
                self.c,
                case_id=str(i),
                test_steps=[f"{n}. 操作" for n in range(1, 5)],
                expected_results=[f"{n}. 允许提交" for n in range(1, 5)],
            )
            for i in range(17)
        ]
        self.data["acceptanceEvidence"] = []
        seen = []

        async def judge(prompt, start):
            data, _ = json.JSONDecoder().raw_decode(prompt[prompt.index('{"blocks":') :])
            keys = data["requiredStepKeys"]
            self.assertLessEqual(len(keys), 32)
            seen.extend(keys)
            return json.dumps(dict(sources={k: ["B"] for k in keys}, changes={}))

        await check_expectations(self.data, self.material, {}, judge)
        self.assertCountEqual(seen, [f"C{i}.{j}" for i in range(1, 18) for j in range(1, 5)])
