"""Adversarial regression coverage for scoped planning and history reuse."""

import unittest

from testing_agent_ai_worker.tasks.functional_case_generate.case_planning import _materialize_plan
from testing_agent_ai_worker.tasks.functional_case_generate.coverage_inputs import (
    library_findings,
    verify_matches,
)
from testing_agent_ai_worker.tasks.functional_case_generate.step_evidence import build_evidence

from .test_coverage_reconciliation import agent, fresh, stored


class ScopedCoverageTests(unittest.IsolatedAsyncioTestCase):
    async def test_partial_history_carries_only_proven_assertions(self):
        ref = dict(stage="case_names", pointId="p")
        goals = [
            dict(id=k, pointId="p", check=v, materialBlockIds=["B1"])
            for k, v in (("g1", "成功"), ("g2", "列表同步"))
        ]
        points = {"P1": dict(module="登录", title="提交成功", ref=ref, assertions=goals)}
        findings = {"L1": library_findings([stored("old")])[0]}
        proof = dict(caseId="L1", trigger=1, observation=1, triggerQuote="提交", resultQuote="成功")
        review = agent(
            dict(verified=["P1"], gaps={}), dict(proofs={"E1": [proof]}, gaps={"E2": "未回读"})
        )
        groups = await verify_matches(
            [dict(pointIds=["P1"], module="登录", findingId="L1")], points, findings, review
        )
        plan = _materialize_plan(groups, points, findings)
        self.assertEqual(plan.targets[0]["assertions"], goals[1:])
        self.assertEqual(plan.findings[0]["coveredAssertionIds"], ["g1"])
        case = fresh("c", "p")
        case.update(assertionSteps={"g2": 1}, expected_results=["列表同步"])
        evidence = build_evidence(goals, [case], plan.findings, [])
        self.assertEqual(evidence[0]["historicalCaseId"], "old")
        self.assertEqual(evidence[1]["evidence"][0]["caseId"], "c")
