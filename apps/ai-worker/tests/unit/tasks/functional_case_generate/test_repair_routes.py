"""A reviewer defines eligibility. Application order determines the repair owner."""

import asyncio
import json
import unittest
from unittest.mock import AsyncMock

from testing_agent_ai_worker.tasks.functional_case_generate.coverage_inputs import (
    library_findings,
    verify_matches,
)
from testing_agent_ai_worker.tasks.functional_case_generate.path_repairs import plan_repairs
from testing_agent_ai_worker.tasks.functional_case_generate.repair_routes import choose_routes
from testing_agent_ai_worker.tasks.functional_case_generate.validation import OutputValidationError

from .test_coverage_reconciliation import fresh, stored
from .test_path_repairs import extension, judge, verified


def eligible(*editable, complete=()):
    return dict(complete=complete, extend=editable)


def frozen(key, decision):
    finding = dict(caseId=key, decision=decision, original=stored(key), pointRefs=[])
    if decision == "modify":
        finding.update(draft=stored(key))
    return finding


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.gap = dict(pointId="p", target="提交后确认未下发", blockId="b")
        self.pool = {
            "N1": fresh("a", "p"),
            "N2": fresh("b", "q"),
            "H1": frozen("old", "modify"),
            "L1": frozen("saved", "reuse"),
        }

    async def route(self, option, key="G1"):
        result = await choose_routes({key: self.gap}, self.pool, judge(dict(options={key: option})))
        return result[key]

    async def test_complete_reuse_then_draft_then_extension_then_new(self):
        for order in [["H1", "L1"], ["L1", "H1"]]:
            self.assertEqual(await self.route(eligible("N1", complete=order)), dict(existing="L1"))
        self.assertEqual(await self.route(eligible("N1", complete=["H1"])), dict(existing="H1"))
        self.assertEqual(await self.route(eligible("N2", "N1")), dict(insert="N1"))
        bot = judge(dict(options={"G1": eligible()}), dict(checks={"G1": {"N1": None, "N2": None}}))
        self.assertEqual(
            await choose_routes({"G1": self.gap}, self.pool, bot), {"G1": dict(new=True)}
        )

    async def test_already_linked_path_cannot_vouch_for_itself(self):
        choice = await self.route(eligible("N2", complete=["N1"]), "T0")
        self.assertEqual(choice, dict(insert="N2"))

    async def test_no_frozen_step_for_acceptance_binding(self):
        self.gap.update(pointOptions={"p": "提交后回读"})
        bot = judge(
            dict(options={"A0": eligible("N2", complete=["L1"])}), dict(checks={"A0": {"N1": None}})
        )
        choice = (await choose_routes({"A0": self.gap}, self.pool, bot))["A0"]
        self.assertEqual(choice, dict(insert="N2"))

    async def test_reserve_only_candidate_first_and_defer_unavoidable_collision(self):
        keys = ["G1", "G2", "G3"]
        candidates = dict(G1=eligible("N1", "N2"), G2=eligible("N1"), G3=eligible("N1"))
        for order in [keys, keys[::-1]]:
            routes = await choose_routes(
                dict.fromkeys(order, self.gap), self.pool, judge(dict(options=candidates))
            )
            self.assertEqual(
                routes, dict(G1=dict(insert="N2"), G2=dict(insert="N1"), G3=dict(defer=True))
            )

    async def test_parallel_inventory_reserves_each_path_once_across_batches(self):
        gaps = {f"G{i:02}": self.gap for i in range(17)}
        active = peak = 0

        async def review(prompt, _):
            nonlocal active, peak
            batch = json.JSONDecoder().raw_decode(prompt[prompt.index('{"gaps":') :])[0]["gaps"]
            active += 1
            peak = max(active, peak)
            await asyncio.sleep(0)
            if "G00" in batch:
                await asyncio.sleep(0)
            active -= 1
            return json.dumps(dict(options={k: eligible("N1") for k in batch}))

        routes = await choose_routes(gaps, self.pool, review)
        self.assertEqual(peak, 2)
        self.assertEqual(list(routes), list(gaps))
        self.assertEqual(routes.pop("G00"), {"insert": "N1"})
        self.assertTrue(all(r == {"defer": True} for r in routes.values()))

    async def test_missing_stage_and_actual_action_outweigh_point_link(self):
        self.gap.update(target="重试尚未成功时仍停留", reason="发布阶段缺口，需回读")
        self.pool["N1"].update(case_title="审核阶段重试", test_steps=["1. 审核时点击重试"])
        self.pool["N2"].update(
            case_title="发布阶段重试",
            test_steps=["1. 发布时点击重试"],
            expected_results=["1. 等待发布"],
        )
        self.assertEqual(await self.route(eligible("N1", "N2")), dict(insert="N2"))

    async def test_bad_inventory_fails_closed(self):
        for opt in (
            eligible("H1"),
            eligible("N3"),
            eligible("N1", "N1"),
            eligible("N2", complete=["N2"]),
        ):
            bot = AsyncMock(return_value=json.dumps(dict(options={"G1": opt})))
            with self.assertRaises(OutputValidationError):
                await choose_routes({"G1": self.gap}, self.pool, bot)

    async def test_model_cannot_move_patch_or_add_new_case_instead(self):
        new = {
            k: v
            for k, v in fresh("new", "p").items()
            if k not in {"case_id", "sourcePoints", "criterionSteps"}
        }
        for bad in (
            extension(insert=dict(extension()["insert"], caseId="N2")),
            extension(case=new, insert=None),
        ):
            bot = judge(dict(options={"G1": eligible("N1")}), *[dict(repairs={"G1": bad})] * 3)
            with self.assertRaises(OutputValidationError):
                await plan_repairs(
                    {"G1": self.gap},
                    self.pool,
                    dict(materialBlocks=[dict(id="b", content={"text": "不可下发"})]),
                    bot,
                )
            self.assertEqual(bot.await_count, 4)

    async def test_planner_checks_alternatives_and_ignores_cancelled_goals(self):
        points = {"P1": dict(title="提交", module="登录")}
        current = library_findings([stored("b")])[0]
        draft = dict(caseId="a", case=stored("a"), draft=stored("a"), decision="modify")
        draft["draft"]["steps"][0]["expected"] = "已修订"
        findings = {
            "L1": current,
            "F1": draft,
            "F2": dict(caseId="obsolete", decision="invalidate"),
        }
        groups = [dict(pointIds=["P1"], module="登录", findingId="F1")]
        for result, expected in [
            (verified("P1#1", "P1"), "L1"),
            (verified("P1#1", P1="不完整"), "F1"),
            (verified(**{"P1": "未通过", "P1#1": "未通过"}), None),
        ]:
            bot = judge(result)
            checked = await verify_matches(groups, points, findings, bot)
            self.assertEqual(checked[0]["findingId"], expected)
            self.assertIn("已修订", bot.await_args.args[0])
            self.assertNotIn("obsolete", bot.await_args.args[0])

    async def test_omitted_path_requires_same_step_evidence_before_new(self):
        bot = judge(
            dict(options={"G1": eligible()}),
            dict(checks={"G1": {"N1": None, "N2": dict(step=1, quote="提交")}}),
        )
        result = await choose_routes({"G1": self.gap}, self.pool, bot)
        self.assertEqual(result, {"G1": dict(insert="N2", anchor=dict(step=1, quote="提交"))})

    async def test_unverified_anchor_cannot_force_a_patch_or_new_case(self):
        for bad in [dict(step=2, quote="提交"), dict(step=1, quote="未实际出现")]:
            bot = judge(
                dict(options={"G1": eligible()}),
                *[dict(checks={"G1": {"N1": bad, "N2": None}})] * 3,
            )
            self.assertEqual(
                await choose_routes({"G1": self.gap}, self.pool, bot), {"G1": {"defer": True}}
            )

    async def test_only_other_candidates_for_this_gap_may_be_reconsidered(self):
        bot = judge(dict(options={"G1": eligible("N2")}), *[dict(checks={"G1": {"N2": None}})] * 3)
        result = await choose_routes({"G1": self.gap}, self.pool, bot)
        self.assertEqual(result, {"G1": dict(insert="N2")})
        self.assertEqual(bot.await_count, 4)
