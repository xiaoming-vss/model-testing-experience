"""Check that sharing an execution preserves observations and evidence."""

import json
import unittest
from copy import deepcopy
from unittest.mock import AsyncMock

from testing_agent_ai_worker.tasks.functional_case_generate.execution_groups import (
    _combine,
    share_execution,
)
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .fixtures import case


class ExecutionGroups(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        cases = []
        evidence = []
        for i, field in enumerate(("姓名", "余额"), 1):
            c = dict(
                case("显示" + field, "账户"),
                case_id=str(i),
                precondition=["已登录"],
                sourcePoints=[dict(stage="case_names", pointId=f"P{i}")],
                test_steps=["1. 查看账户"],
                expected_results=["1. 显示" + field],
            )
            cases.append(c)
            evidence.append(
                dict(
                    caseId=str(i),
                    assertionId=f"G1.{i}",
                    assertion=field,
                    step=1,
                    action=c["test_steps"][0],
                    expected=c["expected_results"][0],
                )
            )
        self.data = dict(
            cases=cases, acceptanceEvidence=[dict(status="covered", evidence=evidence)]
        )
        self.plan = dict(
            groupId="B1",
            members=["C1", "C2"],
            title="显示账户信息",
            steps=[dict(action="查看账户", sources=["C1.1", "C2.1"])],
        )

    def generate(self, approve=True):
        return AsyncMock(
            side_effect=[
                json.dumps(dict(plans=[self.plan])),
                json.dumps(dict(decisions=[dict(planId="M1", approve=approve, reason="复核完成")])),
            ]
        )

    async def test_preserve_results_and_links(self):
        await share_execution(self.data, self.generate())
        (c,) = self.data["cases"]
        self.assertEqual(c["expected_results"], ["1. 显示姓名 显示余额"])
        self.assertEqual([p["pointId"] for p in c["sourcePoints"]], ["P1", "P2"])
        for i, link in enumerate(self.data["acceptanceEvidence"][0]["evidence"], 1):
            self.assertEqual(
                link,
                dict(
                    caseId="1",
                    step=1,
                    assertionId=f"G1.{i}",
                    assertion=("姓名", "余额")[i - 1],
                    action="1. 查看账户",
                    expected="1. 显示姓名 显示余额",
                ),
            )

    async def test_rejected_or_unavailable(self):
        original = deepcopy(self.data)
        for generate in (self.generate(False), AsyncMock(side_effect=TimeoutError)):
            await share_execution(self.data, generate)
            self.assertEqual(self.data, original)

    async def test_incompatible_or_pending(self):
        for change in (dict(priority="1"), dict(case_type="其他"), dict(precondition=[])):
            data = deepcopy(self.data)
            data["cases"][0].update(change)
            generate = self.generate()
            await share_execution(data, generate)
            generate.assert_not_called()
        self.data["acceptanceEvidence"][0]["status"] = "needs_review"
        generate = self.generate()
        await share_execution(self.data, generate)
        generate.assert_not_called()

    async def test_duplicate_evidence_retains_originals(self):
        self.data["acceptanceEvidence"][0]["evidence"][1]["assertion"] = "姓名"
        original = deepcopy(self.data)
        await share_execution(self.data, self.generate())
        self.assertEqual(self.data, original)

    async def test_different_observation_depths_keep_both_cases(self):
        c = self.data["cases"][0]
        c["test_steps"].append("2. 打开详情")
        c["expected_results"].append("2. 显示明细")
        self.plan["steps"] = [
            dict(action="查看账户", sources=["C1.1"]),
            dict(action="打开详情", sources=["C1.2", "C2.1"]),
        ]
        original = deepcopy(self.data)
        await share_execution(self.data, self.generate())
        self.assertEqual(self.data, original)

    def test_lost_repeated_or_reordered_steps(self):
        a, b = self.data["cases"]
        b["expected_results"].append("2. 显示明细")
        for refs in (["C1.1", "C2.1"], ["C1.1", "C2.1", "C2.1", "C2.2"], ["C1.1", "C2.2", "C2.1"]):
            self.plan["steps"] = [dict(action="查看", sources=[ref]) for ref in refs]
            with self.assertRaises(ModelContractError):
                _combine(self.plan, {"C1": a, "C2": b})
