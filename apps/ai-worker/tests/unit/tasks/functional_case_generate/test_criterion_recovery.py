"""Dense planning and source-local recovery of incomplete criterion bindings."""

import copy
import json
import unittest
from unittest.mock import AsyncMock

from testing_agent_ai_worker.tasks.functional_case_generate.case_planning import _materialize_plan
from testing_agent_ai_worker.tasks.functional_case_generate.target_batches import generate_targets
from testing_agent_ai_worker.tasks.functional_case_generate.validation import OutputValidationError

from .test_case_planning import group, point
from .test_detailed_recovery import reply, row, truncated
from .test_step_evidence import criterion


def inputs(counts):
    points = {}
    for n, count in enumerate(counts, 1):
        pid = f"tp-{n}"
        points[f"P{n}"] = dict(
            point(pid, "登录"),
            criteria=[
                dict(criterion(f"G{n}_{i}", "提交", "成功"), pointIds=[pid]) for i in range(count)
            ],
        )
    return points


def merged(counts):
    points = inputs(counts)
    target = dict(
        id="P1",
        module="登录",
        title="合并目标",
        pointRefs=[p["ref"] for p in points.values()],
        criteria=[g for p in points.values() for g in p["criteria"]],
        ruleImpacts=[],
    )
    return dict(
        model_name="登录",
        targets=[target],
        payload=dict(
            testPoints=[dict(id=p["ref"]["pointId"], name=p["title"]) for p in points.values()]
        ),
    )


def bound(title, keys):
    return row("P1", title, criterionSteps=dict.fromkeys(keys, 1))


class CriterionRecoveryTests(unittest.IsolatedAsyncioTestCase):
    def test_dense_plan_restores_each_owner_module_and_attached_supplements(self):
        points = inputs([8, 11, 17])
        points["P2"]["module"] = "其他"
        extra = dict(stage="historical_test_case_verification", pointId="h", assertion="通知")
        points["P3"]["also"] = [extra]
        plan = _materialize_plan([group(list(points), "登录")], points, {})
        self.assertEqual([t["id"] for t in plan.targets], ["P1", "P2", "P3"])
        self.assertEqual([len(t["criteria"]) for t in plan.targets], [8, 11, 17])
        self.assertEqual(plan.targets[1]["module"], "其他")
        self.assertEqual(plan.targets[2]["pointRefs"], [points["P3"]["ref"], extra])

    def test_boundary_single_source_and_history_stay_intact(self):
        for counts in ([12, 12], [29]):
            points = inputs(counts)
            self.assertEqual(
                len(_materialize_plan([group(list(points), "登录")], points, {}).targets), 1
            )
        points = inputs([8, 11, 17])
        finding = dict(caseId="old", decision="reuse", case={"title": "已有"})
        plan = _materialize_plan([group(list(points), "登录", "L1")], points, {"L1": finding})
        self.assertEqual(plan.targets, [])
        self.assertEqual(len(plan.findings[0]["pointRefs"]), 3)

    async def generate(self, batch, *responses):
        self.model = AsyncMock(side_effect=responses)
        original = copy.deepcopy(batch)
        result = await generate_targets(batch, 1, json.dumps, self.model)
        self.assertEqual(original, batch)
        return json.loads(result)["cases"]

    async def test_replay_missing_two_sources_only(self):
        batch = merged([8, 11, 17])
        rows = [
            bound(str(n), [f"G{n}_{i}" for i in range(count)])
            for n, count in enumerate([8, 11, 17], 1)
        ]
        result = await self.generate(batch, *map(reply, rows))
        self.assertEqual(result, rows)
        for n, call in enumerate(self.model.await_args_list[1:], 2):
            data = json.JSONDecoder().raw_decode(call.args[0])[0]
            self.assertEqual([p["id"] for p in data["payload"]["testPoints"]], [f"tp-{n}"])
            self.assertEqual(
                [g["id"] for g in data["targets"][0]["criteria"]],
                list(rows[n - 1]["criterionSteps"]),
            )

    async def test_patch_omission_keeps_target_siblings_and_approved_criteria(self):
        batch = merged([1, 1, 1])
        batch["targets"].append(
            dict(id="P4", module="登录", pointRefs=[dict(stage="case_names", pointId="tp-4")])
        )
        rows = [bound(str(n), [f"G{n}_0"]) for n in [1, 2, 3]]
        result = await self.generate(batch, reply(row("P4")), *map(reply, rows))
        self.assertEqual(result, rows + [row("P4")])
        self.assertEqual(len({c.args[1] for c in self.model.await_args_list}), 4)

    async def test_partial_owner_only_requests_unbound_condition(self):
        batch = merged([2, 1])
        first = bound("已有", ["G1_0", "G2_0"])
        last = bound("补充", ["G1_1"])
        self.assertEqual(await self.generate(batch, reply(first), reply(last)), [first, last])
        text = self.model.await_args.args[0]
        self.assertNotIn("G1_0", text)
        self.assertNotIn("G2_0", text)
        self.assertIn("G1_1", text)

    async def test_invalid_source_patch_does_not_publish_or_rewrite(self):
        first = bound("已有", ["G1_0"])
        for second in [
            reply(bound("已有", ["G2_0"])),
            reply(bound("错绑", ["G1_0"])),
            reply(row("P1", "越界", criterionSteps={"G2_0": 2})),
            "CLARIFICATION_REQUIRED: 需确认",
            truncated(),
        ]:
            with self.subTest(second=second), self.assertRaises(OutputValidationError):
                await self.generate(merged([1, 1]), reply(first), second)
            self.assertEqual(self.model.await_count, 2)

    async def test_truncated_patch_retries_only_the_compound_sources(self):
        batch = merged([1, 1])
        batch["targets"].append(
            dict(id="P3", module="登录", pointRefs=[dict(stage="case_names", pointId="tp-3")])
        )
        rows = [bound(str(n), [f"G{n}_0"]) for n in (1, 2)]
        result = await self.generate(batch, reply(row("P3")), truncated(), *map(reply, rows))
        self.assertEqual(result, rows + [row("P3")])
        self.assertEqual(self.model.await_count, 4)

    async def test_history_only_source_cannot_be_replaced_by_functional_steps(self):
        batch = merged([1, 1])
        batch["targets"][0]["pointRefs"].append(
            dict(stage="historical_test_case_verification", pointId="old")
        )
        batch["targets"].append(
            dict(id="P3", module="登录", pointRefs=[dict(stage="case_names", pointId="tp-3")])
        )
        with self.assertRaises(OutputValidationError):
            await self.generate(batch, reply(row("P3")), truncated())
        self.assertEqual(self.model.await_count, 2)

    async def test_restart_keeps_partial_binding_and_completed_source(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from testing_agent_ai_worker.tasks.functional_case_generate.batch_checkpoint import (
            BatchCheckpoint,
        )
        from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
            ValidationContext,
            context,
        )

        batch = merged([1, 1, 1])
        rows = [bound(str(n), [f"G{n}_0"]) for n in (1, 2, 3)]
        with TemporaryDirectory() as temp:
            root = Path(temp)

            async def restart(*replies):
                token = context.set(
                    ValidationContext(
                        root / "diagnostics",
                        lambda _: None,
                        checkpoint=BatchCheckpoint(root / "cache", "attempt"),
                    )
                )
                try:
                    return await self.generate(batch, *replies)
                finally:
                    context.reset(token)

            with self.assertRaises(ConnectionError):
                await restart(reply(rows[0]), reply(rows[1]), ConnectionError())
            self.assertEqual(await restart(reply(rows[2])), rows)
            self.assertEqual(self.model.await_count, 1)
            text = self.model.await_args.args[0]
            self.assertIn("G3_0", text)
            self.assertNotIn("G1_0", text)
            self.assertNotIn("G2_0", text)

    async def test_single_compound_truncation_splits_sources(self):
        rows = [bound(str(n), [f"G{n}_0"]) for n in (1, 2)]
        self.assertEqual(await self.generate(merged([1, 1]), truncated(), *map(reply, rows)), rows)

    async def test_pre_split_plan_keeps_completed_patch_owners(self):
        points = inputs([8, 11, 17])
        plan = _materialize_plan([group(list(points), "登录")], points, {})
        batch = merged([8, 11, 17])
        batch["targets"] = plan.targets
        rows = [
            row(t["id"], criterionSteps={g["id"]: 1 for g in t["criteria"]}) for t in plan.targets
        ]
        self.assertEqual(await self.generate(batch, *map(reply, rows)), rows)
        data = json.JSONDecoder().raw_decode(self.model.await_args.args[0])[0]
        self.assertEqual([t["id"] for t in data["targets"]], ["P3"])
