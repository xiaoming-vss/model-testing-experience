"""P0 recovery is local to one attempt and still requires a complete valid batch."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from testing_agent_ai_worker.tasks.functional_case_generate import detailed_batches
from testing_agent_ai_worker.tasks.functional_case_generate.batch_checkpoint import BatchCheckpoint
from testing_agent_ai_worker.tasks.functional_case_generate.case_planning import CasePlan
from testing_agent_ai_worker.tasks.functional_case_generate.coverage_reconciliation import reconcile
from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
    OutputValidationError,
    ValidationContext,
    context,
)

from .fixtures import case, traceable_modules
from .test_coverage_reconciliation import stored
from .test_step_evidence import criterion


def row(key, title=None, **fields):
    return dict(case(title or key), generationTargetId=key, **fields)


def reply(*rows):
    return json.dumps({"cases": rows})


def truncated():
    return SimpleNamespace(content="incomplete", finish_reason="length")


class DetailedRecoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.agent = AsyncMock()
        self.agent.__aenter__.return_value = self.agent
        self.points = traceable_modules("登录", "登录", "登录")
        self.targets = [
            dict(id=p["id"], module="登录", pointRefs=[dict(stage="case_names", pointId=p["id"])])
            for p in self.points["testPoints"]
        ]
        self.review = self.enterContext(patch.object(detailed_batches, "review_cases"))
        self.review.side_effect = lambda **kw: (kw["cases"], [])

    async def generate(self, *responses):
        self.agent.run.reset_mock()
        self.agent.run.side_effect = responses
        with patch.object(
            detailed_batches, "plan_case_generation", return_value=CasePlan(self.targets, [])
        ):
            result = await detailed_batches.run_functional_detailed_case_batches(
                source_text="{}",
                requirement_analysis_json="{}",
                case_names_json=json.dumps(self.points),
                session_key="run",
                skill_name="cases",
                from_config=lambda **_: self.agent,
            )
        return [c["case_title"] for c in json.loads(result)["cases"]]

    async def test_unowned_goals_stop_before_library_model(self):
        self.points.update(
            reviewStatus="independent_review_failed",
            acceptanceCriteria=[
                dict(criterion("G18", "提交", "保存"), pointIds=[]),
                dict(criterion("G89", "刷新", "回读"), pointIds=[]),
            ],
        )
        with self.assertRaisesRegex(OutputValidationError, "G18.*B1.*G89"):
            await detailed_batches.run_functional_detailed_case_batches(
                source_text=json.dumps({"effectiveDecisions": [{"id": "d"}]}),
                requirement_analysis_json="{}",
                case_names_json=json.dumps(self.points),
                session_key="run",
                skill_name="cases",
                from_config=lambda **_: self.agent,
                history_planning={"currentCases": [stored("old")]},
            )
        self.agent.run.assert_not_awaited()

    async def test_missing_and_unknown_target_only_regenerates_missing(self):
        result = await self.generate(reply(row("P3"), row("P1"), row("P9")), reply(row("P2")))
        self.assertEqual(result, ["P1", "P2", "P3"])
        prompt = self.agent.run.await_args.args[0]
        self.assertIn('"P2"', prompt)
        self.assertNotIn('"P1"', prompt)
        self.assertNotIn('"P3"', prompt)
        self.review.assert_awaited_once()

    async def test_invalid_sibling_invalidates_whole_target_only(self):
        result = await self.generate(
            reply(row("P1"), row("P2", "old"), row("P2", priority="0"), row("P3")),
            reply(row("P2", "a"), row("P2", "b")),
        )
        self.assertEqual(result, ["P1", "a", "b", "P3"])

    async def test_skips_unknown_when_all_required_targets_valid(self):
        result = await self.generate(reply(row("P1"), row("P2"), row("P3"), row("P4")))
        self.assertEqual(result, ["P1", "P2", "P3"])
        self.assertEqual(self.agent.run.await_count, 1)

    async def restart(self, *responses):
        token = context.set(
            ValidationContext(
                self.root / "diagnostics",
                lambda _: None,
                checkpoint=BatchCheckpoint(self.root / "cache", "attempt"),
            )
        )
        try:
            return await self.generate(*responses)
        finally:
            context.reset(token)

    async def test_truncation_splits_and_restores_completed_child(self):
        with self.assertRaises(ConnectionError):
            await self.restart(truncated(), reply(row("P1")), ConnectionError())
        self.review.assert_not_awaited()
        self.assertEqual(len({c.kwargs["session_key"] for c in self.agent.run.await_args_list}), 3)
        result = await self.restart(reply(row("P2"), row("P3")))
        self.assertEqual(result, ["P1", "P2", "P3"])
        self.assertEqual(self.agent.run.await_count, 1)

    async def test_duplicate_across_split_cannot_be_delivered(self):
        with self.assertRaises(OutputValidationError):
            await self.generate(truncated(), reply(row("P1")), reply(row("P2", "P1"), row("P3")))
        self.review.assert_not_awaited()

    async def test_clarification_cancellation_and_single_truncation_do_not_retry(self):
        for response, error in [
            ("CLARIFICATION_REQUIRED: 请确认", OutputValidationError),
            (asyncio.CancelledError(), asyncio.CancelledError),
            (truncated(), OutputValidationError),
        ]:
            with self.subTest(error=error), self.assertRaises(error):
                await self.generate(truncated(), response)
            self.assertEqual(self.agent.run.await_count, 2)
        self.review.assert_not_awaited()

    async def test_coverage_truncation_keeps_each_material_block(self):
        judge = AsyncMock(
            side_effect=[
                truncated(),
                *[
                    json.dumps(
                        dict(
                            gaps=[dict(pointId=None, blockId=k, target="提交", reason="缺口")],
                            overlaps=[],
                        )
                    )
                    for k in ["B1", "B2"]
                ],
            ]
        )
        material = dict(materialBlocks=[dict(id=k, content=k) for k in ["B1", "B2"]])
        gaps = await reconcile([], [], [], [], material, [], judge)
        self.assertEqual([g["blockId"] for g in gaps], ["B1", "B2"])
        self.assertNotIn('"B2"', judge.await_args_list[1].args[0])
        self.assertNotIn('"B1"', judge.await_args_list[2].args[0])

    async def test_patch_restart_uses_verified_targets_and_rejects_bad_patch(self):
        with self.assertRaises(OutputValidationError):
            await self.restart(reply(row("P1"), row("P3")), reply(row("P9")))
        self.assertEqual(self.agent.run.await_count, 2)
        self.review.assert_not_awaited()
        result = await self.restart(reply(row("P2")))
        self.assertEqual(result, ["P1", "P2", "P3"])
        self.assertEqual(self.agent.run.await_count, 1)
        self.assertNotIn('"P1"', self.agent.run.await_args.args[0])

    async def test_unassignable_batch_retries_in_smaller_groups(self):
        result = await self.generate(
            reply(row("other")), reply(row("P1")), reply(row("P2"), row("P3"))
        )
        self.assertEqual(result, ["P1", "P2", "P3"])

    async def test_split_plan_still_assigns_every_point_once(self):
        from .test_case_planning import group

        self.agent.run.side_effect = [
            truncated(),
            json.dumps(dict(groups=[group(["P1"], "登录")])),
            json.dumps(dict(groups=[group(["P2", "P3"], "登录")])),
            reply(row("P1"), row("P2")),
        ]
        result = await detailed_batches.run_functional_detailed_case_batches(
            source_text="{}",
            requirement_analysis_json="{}",
            case_names_json=json.dumps(self.points),
            session_key="run",
            skill_name="cases",
            from_config=lambda **_: self.agent,
        )
        self.assertEqual(
            [ref["pointId"] for c in json.loads(result)["cases"] for ref in c["sourcePoints"]],
            ["P1", "P2", "P3"],
        )
        self.assertEqual(len({c.kwargs["session_key"] for c in self.agent.run.await_args_list}), 4)

    async def test_depth_limit_and_single_material_failure_are_terminal(self):
        for count, expected in [(1, 1), (32, 5)]:
            judge = AsyncMock(return_value=truncated())
            with self.assertRaisesRegex(OutputValidationError, "截断"):
                await reconcile(
                    [],
                    [],
                    [],
                    [],
                    {"materialBlocks": [dict(id=f"b{i}") for i in range(count)]},
                    [],
                    judge,
                )
            self.assertEqual(judge.await_count, expected)

    async def test_merged_point_extra_alias_does_not_lose_criteria(self):
        first = dict(criterion("G1", "提交", "成功"), pointIds=["P1"])
        other = dict(criterion("G2", "回读", "一致"), pointIds=["P2"])
        self.targets[0].update(
            criteria=[first, other],
            pointRefs=[dict(stage="case_names", pointId=i) for i in ["P1", "P2"]],
        )
        self.targets.pop(1)

        def review(**kwargs):
            cases = kwargs["cases"]
            self.assertEqual([c.get("criterionSteps") for c in cases[:2]], [{"G1": 1}, {"G2": 1}])
            return cases, []

        self.review.side_effect = review
        result = await self.generate(
            reply(
                row("P1", criterionSteps={"G1": 1}), row("P2", criterionSteps={"G2": 1}), row("P3")
            ),
            reply(row("P1", "回读", criterionSteps={"G2": 1})),
        )
        self.assertEqual(result, ["P1", "回读", "P3"])
        prompt = self.agent.run.await_args.args[0]
        self.assertIn('"G2"', prompt)
        self.assertNotIn('"G1"', prompt)
        self.assertNotIn('"pointId": "P3"', prompt)
        self.review.assert_awaited_once()

    async def test_bad_patch_collision_is_not_saved_as_a_good_checkpoint(self):
        with self.assertRaises(OutputValidationError):
            await self.restart(reply(row("P1"), row("P3")), reply(row("P2", "P1")))
        self.review.assert_not_awaited()
        result = await self.restart(reply(row("P2")))
        self.assertEqual(result, ["P1", "P2", "P3"])
        self.assertEqual(self.agent.run.await_count, 1)

    async def test_single_block_paginates_whole_cases_and_deduplicates_gaps(self):
        from .test_coverage_reconciliation import fresh

        raw = json.dumps(
            dict(gaps=[dict(pointId=None, blockId="b", target="提交", reason="缺口")], overlaps=[])
        )
        judge = AsyncMock(side_effect=[truncated(), raw, raw])
        with patch(
            "testing_agent_ai_worker.tasks.functional_case_generate.coverage_reconciliation.duplicate_candidates",
            return_value=[],
        ):
            gaps = await reconcile(
                [fresh("a", "p1"), fresh("b", "p2")],
                [],
                [],
                [],
                dict(materialBlocks=[dict(id="b")]),
                [],
                judge,
            )
        self.assertEqual(len(gaps), 1)
        for call, expected in zip(judge.await_args_list[1:], ["N1", "N2"], strict=True):
            text = call.args[0]
            page = json.JSONDecoder().raw_decode(text[text.index('{"blocks":') :])[0]
            self.assertEqual(list(page["cases"]), [expected])
            self.assertEqual(page["cases"][expected]["steps"], [["1. 提交", "1. 成功"]])
