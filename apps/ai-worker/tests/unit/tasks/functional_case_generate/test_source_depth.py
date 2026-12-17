"""Original-source accounting, causal checks, bounded and cancellable review."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from threading import BoundedSemaphore

from testing_agent_ai_worker.tasks.functional_case_generate.coverage import (
    account_for_goals,
    build_inventory,
    check_source_partition,
)
from testing_agent_ai_worker.tasks.functional_case_generate.remaining_goals import (
    complete_missing_goals,
)
from testing_agent_ai_worker.tasks.functional_case_generate.review_batches import review_batches
from testing_agent_ai_worker.tasks.functional_case_generate.step_evidence import (
    missing_triggers,
    refine_evidence,
)
from testing_agent_ai_worker.tasks.functional_case_generate.traceable_review import (
    generate_traceable_points,
)
from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
    ValidationContext,
    context,
)
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .fixtures import analysis, material, traceable_points


def group(block):
    return dict(
        context="发货前",
        checks=[dict(action="取消订单并重开", expected="已取消")],
        materialBlockIds=[block],
    )


class SourceDepth(unittest.IsolatedAsyncioTestCase):
    def test_every_unit_needs_a_primary_witness_or_an_explanation(self):
        for goals, skipped in [
            ([group("B")], {}),
            ([group("B"), group("X")], {"C": "标题"}),
            ([group("B")], {"C": "标题", "B": "重复"}),
        ]:
            with self.assertRaises(ModelContractError):
                check_source_partition(dict(goals=goals, nonGoals=skipped), {"B", "C"})
        check_source_partition(dict(goals=[group("B")], nonGoals={"C": "标题"}), {"B", "C"})

    async def test_sharded_sources_and_gap_audit_preserve_frozen_refs(self):
        blocks = [
            {"id": "B", "content": {"items": ["取消", "关闭"]}},
            {"id": "T", "content": {"rows": [["费用"], ["免费"]]}},
        ]
        blocks.extend({"id": f"S{i}"} for i in range(15))
        material = {"materialBlocks": blocks}

        async def reply(phase, prompt):
            if phase == "gaps":
                self.assertIn("收费表头", prompt)
                return json.dumps(dict(goals=[group("S14")]))
            if phase == "inventory":
                await asyncio.sleep(0.01)
                return json.dumps(
                    dict(
                        goals=[group("B#1"), group("T#2")],
                        nonGoals={
                            "B#2": "未决",
                            "T#1": "收费表头",
                            **{f"S{i}": "标题" for i in range(12)},
                        },
                    )
                )
            return json.dumps(dict(goals=[group("S12")], nonGoals={"S13": "无操作", "S14": "背景"}))

        result = await build_inventory("检查", material, {}, reply)
        self.assertEqual(list(result), ["G1"])
        self.assertEqual(result["G1"]["materialBlockIds"], ["B", "T", "S12", "S14"])

    def test_missing_trigger_becomes_local_repair(self):
        c = dict(
            case_id="1",
            case_title="取消退款",
            test_steps=["1. 查看结果"],
            sourcePoints=[dict(stage="case_names", pointId="P")],
        )
        inputs = {"cases": [c]}
        self.assertEqual(missing_triggers(inputs, [0])[0]["testPointIds"], ["P"])
        self.assertFalse(missing_triggers(inputs, [1]))
        for invalid in ([], [2]):
            with self.assertRaises(ModelContractError):
                missing_triggers(inputs, invalid)

    async def test_order_limit_and_release_after_exception(self):
        limiter = BoundedSemaphore(2)
        token = context.set(
            ValidationContext(
                Path("."), lambda _: None, review_concurrency=3, review_limiter=limiter
            )
        )
        active = peak = 0

        async def job(i):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            try:
                await asyncio.sleep(0.005 if i % 2 else 0.01)
                if i == 7:
                    raise ValueError
                return i
            finally:
                active -= 1

        try:
            self.assertEqual(await review_batches(range(4), job), list(range(4)))
            self.assertEqual(peak, 2)
            with self.assertRaises(ValueError):
                await review_batches(range(7, 12), job)
            self.assertEqual(active, 0)
            self.assertTrue(limiter.acquire(False))
            self.assertTrue(limiter.acquire(False))
        finally:
            context.reset(token)

    async def test_late_failure_cannot_publish_partial_assertion_edits(self):
        rows = [
            dict(
                context="发货",
                action="重开",
                expected="已发货",
                evidence=[dict(caseId="X", step=1)],
            )
            for _ in range(33)
        ]
        original = json.dumps(rows)

        async def judge(prompt, offset):
            if offset:
                await asyncio.sleep(0.01)
                raise TimeoutError
            return json.dumps(
                dict(unchanged=[f"L{i}" for i in range(1, 33)], revised={}, unresolved={})
            )

        with self.assertRaises(TimeoutError):
            await refine_evidence(
                rows,
                [
                    dict(
                        case_id="X",
                        precondition=[],
                        test_steps=["重开"],
                        expected_results=["已发货"],
                    )
                ],
                judge,
            )
        self.assertEqual(json.dumps(rows), original)


class MissingGoals(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.candidate = traceable_points()
        goal = dict(
            id="G1",
            context="已登录",
            action="退出",
            expected="返回登录页面",
            pointIds=[],
            materialBlockIds=["B1"],
        )
        issues = account_for_goals(
            dict(matches={"G1": []}, excluded={}), {"G1": goal}, self.candidate["testPoints"]
        )
        self.candidate.update(
            reviewStatus="independent_review_failed", reviewIssues=issues, acceptanceCriteria=[goal]
        )
        self.draft = traceable_points()
        self.draft["testPoints"][0].update(id="P2", name="【登录】验证退出后回到登录页面")
        self.review = dict(issues=[], matches=dict(G1=["P2"]), excluded={})
        self.calls = []

    async def reply(self, prompt, phase):
        self.calls.append(phase)
        return json.dumps(self.draft if phase == "supplement" else self.review)

    async def recover(self):
        return await complete_missing_goals(self.candidate, material(), analysis(), self.reply)

    async def test_only_append_with_independent_witness(self):
        snapshot = json.dumps(self.candidate)
        out = await self.recover()
        self.assertEqual(json.dumps(self.candidate), snapshot)
        self.assertEqual(self.calls, ["supplement", "supplement-review"])
        self.assertEqual(out["reviewStatus"], "independent_reviewed")
        self.assertEqual(out["testPoints"], self.candidate["testPoints"] + self.draft["testPoints"])
        self.assertEqual(out["acceptanceCriteria"][0]["pointIds"], ["P2"])
        self.assertNotIn("reviewIssues", out)

    async def test_rejection_or_unreferenced_addition_remains_failed(self):
        for refs in ([], ["P1"]):
            self.review["matches"]["G1"] = refs
            self.assertIs(await self.recover(), self.candidate)
        self.assertEqual(len(self.calls), 4)

    async def test_independent_issue_survives_local_repair(self):
        point = self.candidate["testPoints"][0]
        unrelated = dict(
            kind="unsupported",
            targetType="testPoint",
            targetId=point["id"],
            issue="名称缺少验收条件",
            suggestion="补充步骤",
            **{k: v for k, v in point.items() if k.endswith("Ids")},
        )
        self.candidate["reviewIssues"].append(unrelated)
        out = await self.recover()
        self.assertEqual(out["reviewStatus"], "independent_review_failed")
        self.assertEqual(out["reviewIssues"], [unrelated])
        self.assertEqual(out["acceptanceCriteria"][0]["pointIds"], ["P2"])
        self.assertEqual(len(self.candidate["reviewIssues"]), 2)

    async def test_unchanged_correction_resumes_only_the_missing_condition(self):
        async def generate(prompt, phase):
            if phase in ("generate", "correct-0"):
                return json.dumps(traceable_points())
            if "coverage" in phase:
                return json.dumps(dict(issues=[], matches=dict(G1=[]), excluded={}))
            if phase.startswith("supplement"):
                return await self.reply(prompt, phase)
            return '{"issues":[]}'

        goal = self.candidate["acceptanceCriteria"][0]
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
                    skill_name="points",
                    generate=generate,
                    goals={"G1": {k: v for k, v in goal.items() if k not in {"pointIds", "id"}}},
                )
            )
        self.assertEqual(result["reviewStatus"], "independent_reviewed")
        self.assertEqual(result["acceptanceCriteria"], [{**goal, "pointIds": ["P2"]}])
        self.assertEqual(self.calls, ["supplement", "supplement-review"])
