"""Adversarial regression coverage for scoped planning and history reuse."""

import unittest

from testing_agent_ai_worker.tasks.functional_case_generate.case_planning import _materialize_plan
from testing_agent_ai_worker.tasks.functional_case_generate.coverage_inputs import (
    library_findings,
    verify_matches,
)
from testing_agent_ai_worker.tasks.functional_case_generate.coverage_reconciliation import reconcile
from testing_agent_ai_worker.tasks.functional_case_generate.coverage_windows import (
    scan_windows,
    size,
)
from testing_agent_ai_worker.tasks.functional_case_generate.step_evidence import build_evidence

from .test_coverage_reconciliation import agent, fresh, stored


class ScopedCoverageTests(unittest.IsolatedAsyncioTestCase):
    def test_bounded_scans_prioritize_linked_cases_and_visit_every_block(self):
        points = [dict(id=str(i), materialBlockIds=[str(i)]) for i in range(52)]
        pool = {f"N{i}": fresh(str(i), str(i)) for i in range(52)}
        rows = {k: dict(title="a" * 80, steps=[("点击", "成功")]) for k in pool}
        payload = dict(
            points={p["id"]: "目标" for p in points},
            blocks={p["id"]: "来源" for p in points},
            cases=rows,
        )
        batches = scan_windows(payload, points, pool, 1200)
        self.assertGreater(len(batches), 1)
        self.assertEqual([k for v in batches for k in v["blocks"]], list(payload["blocks"]))
        for window in batches:
            self.assertLessEqual(size(window), 1200)
            for key in window["blocks"]:
                self.assertEqual(window["cases"]["N" + key], rows["N" + key])

    async def test_partial_history_carries_only_proven_criteria(self):
        ref = dict(stage="case_names", pointId="p")
        goals = [
            dict(id=k, pointIds=["p"], context="编辑", action="提交", expected=v)
            for k, v in (("g1", "成功"), ("g2", "列表同步"))
        ]
        points = {"P1": dict(module="登录", title="提交成功", ref=ref, criteria=goals)}
        findings = {"L1": library_findings([stored("old")])[0]}
        proof = dict(caseId="L1", trigger=1, observation=1, triggerQuote="提交", resultQuote="成功")
        review = agent(
            dict(verified=["P1"], gaps={}), dict(proofs={"E1": [proof]}, gaps={"E2": "未回读"})
        )
        groups = await verify_matches(
            [dict(pointIds=["P1"], module="登录", findingId="L1")], points, findings, review
        )
        plan = _materialize_plan(groups, points, findings)
        self.assertEqual(plan.targets[0]["criteria"], goals[1:])
        case = fresh("c", "p")
        case.update(criterionSteps={"g2": 1}, expected_results=["列表同步"])
        evidence = build_evidence(goals, [case], plan.findings, [])
        self.assertEqual(evidence[0]["historicalCaseId"], "old")
        self.assertEqual(evidence[1]["evidence"][0]["caseId"], "c")

    async def test_cross_module_pair_transfers_review_and_steps_after_approval(self):
        a, b = fresh("a", "g1"), fresh("b", "g2")
        b.update(case_module="结算", case_title="不同的标题")
        cases = [a, b]
        issues = [dict(kind="readability", caseIds=["b"])]
        judge = agent(
            dict(gaps=[], overlaps=[]),
            dict(decisions={"D1": dict(approve=True, steps=[1], reason="相同")}),
        )
        await reconcile(cases, [], issues, [], {}, [], judge)
        self.assertEqual(cases, [a])
        self.assertEqual(issues[0]["caseIds"], ["a"])
        self.assertEqual(a["criterionSteps"], {"g1": 1, "g2": 1})
        self.assertEqual(len(a["sourcePoints"]), 2)
