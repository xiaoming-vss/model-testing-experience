"""Only independently verified additions may change existing coverage."""

import json
import unittest
from copy import deepcopy
from unittest.mock import AsyncMock

from testing_agent_ai_worker.tasks.functional_case_generate.final_repairs import repair_remaining
from testing_agent_ai_worker.tasks.functional_case_generate.path_repairs import (
    insert_steps,
    plan_repairs,
)
from testing_agent_ai_worker.tasks.functional_case_generate.validation import OutputValidationError

from .test_coverage_reconciliation import fresh, stored


def judge(*outputs):
    return AsyncMock(side_effect=[json.dumps(out) for out in outputs])


def options(**owners):
    return dict(
        options={
            k: dict(complete=[], extend=[owner] if owner else []) for k, owner in owners.items()
        }
    )


def point_reviews(*keys, **gaps):
    return [verified(*keys, **gaps)] + ([verified(**gaps)] if gaps else [])


def extension(**changes):
    patch = dict(caseId="N1", afterStep=1, steps=[dict(action="刷新状态", expected="仍未下发")])
    return (
        dict(existing=None, case=None, insert=patch, quote="不可下发", reason="追加回读") | changes
    )


def verified(*keys, **gaps):
    return dict(verified=keys, gaps=gaps)


class RepairTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.case = fresh("a", "p")
        self.case.pop("criterionSteps")
        self.points = [dict(id="p", name="提交后不自动下发", materialBlockIds=["b"])]
        self.issue = dict(
            kind="unmet_target",
            caseIds=["a"],
            testPointIds=["p"],
            materialBlockIds=["b"],
            issue="缺少回读",
        )
        self.data = dict(
            cases=[self.case],
            historicalCaseFindings=[],
            reviewIssues=[self.issue],
            acceptanceEvidence=[],
        )
        self.material = dict(materialBlocks=[dict(id="b", content=dict(text="提交后不可下发"))])

    async def run_repair(self, bot):
        await repair_remaining(
            self.data, self.points, [], self.material, bot, list(self.data.get("reviewIssues", []))
        )

    def test_preserves_original_ordinals_before_and_after_step_binding(self):
        case = self.case
        case.update(
            test_steps=["1. 提交", "2. 预览"],
            expected_results=["1. 成功", "2. 原数据"],
            criterionSteps={"a": 1, "b": 2},
        )
        evidence = [
            dict(evidence=[dict(caseId="a", step=2, assertionId="G.1"), dict(caseId="z", step=2)])
        ]
        insert_steps(case, extension()["insert"], evidence)
        self.assertEqual(case["criterionSteps"], {"a": 1, "b": 3})
        self.assertEqual(case["test_steps"], ["1. 提交", "2. 刷新状态", "3. 预览"])
        self.assertEqual(
            evidence[0]["evidence"],
            [
                dict(caseId="a", step=3, assertionId="G.1", action="3. 预览", expected="3. 原数据"),
                dict(caseId="z", step=2),
            ],
        )

    async def test_verified_extension_no_new_case_and_no_second_pass(self):
        bot = judge(
            options(T0="N1"), dict(repairs={"T0": extension()}), verified("T0"), *point_reviews("p")
        )
        await self.run_repair(bot)
        self.assertNotIn("reviewIssues", self.data)
        self.assertEqual(len(self.data["cases"]), 1)
        self.assertEqual(self.data["cases"][0]["test_steps"], ["1. 提交", "2. 刷新状态"])
        self.assertEqual(self.data["coverageChecks"][0]["caseId"], "a")
        before = deepcopy(self.data)
        await self.run_repair(bot)
        self.assertEqual(before, self.data)
        self.assertEqual(bot.await_count, 4)

    async def test_independent_rejection_or_target_failure_has_no_side_effects(self):
        before = deepcopy(self.data)
        for reviews in (
            [verified(T0="重复")],
            [verified("T0"), *point_reviews(p="仍无回读")],
        ):
            await self.run_repair(
                judge(options(T0="N1"), dict(repairs={"T0": extension()}), *reviews)
            )
            self.assertEqual(self.data, before)

    async def test_frozen_path_can_only_be_supplemented_by_separate_candidate(self):
        existing = dict(
            caseId="old",
            decision="reuse",
            original=stored("old"),
            pointRefs=[dict(stage="case_names", pointId="p")],
        )
        self.data.update(cases=[], historicalCaseFindings=[existing])
        self.issue["caseIds"] = ["old"]
        original = deepcopy(existing)
        new = {
            k: v
            for k, v in fresh("回读", "p").items()
            if k not in {"case_id", "sourcePoints", "criterionSteps"}
        }
        bot = judge(
            options(T0=None),
            dict(repairs={"T0": extension(case=new, insert=None)}),
            verified("T0"),
            verified("p"),
            verified("p"),
        )
        await self.run_repair(bot)
        self.assertEqual(self.data["historicalCaseFindings"], [original])
        self.assertEqual(len(self.data["cases"]), 1)
        self.assertEqual(self.data["cases"][0]["case_id"], self.data["coverageChecks"][0]["caseId"])
        self.assertNotEqual(self.data["cases"][0]["case_id"], "old")

    async def test_must_rebind_criterion_to_verified_owner_and_step(self):
        self.data.pop("reviewIssues")
        row = dict(
            id="G",
            context="提交",
            action="刷新",
            expected="仍未下发",
            pointIds=["p"],
            materialBlockIds=["b"],
            status="needs_review",
            evidence=[dict(caseId="a", step=1, assertion="仍未下发", reviewReason="未刷新")],
        )
        self.data["acceptanceEvidence"] = [row]
        before = deepcopy(self.data)
        proposal = dict(repairs={"A0": extension(pointId="p")})
        await self.run_repair(
            judge(
                options(A0="N1"), proposal, verified("A0"), dict(bindings={}, gaps={"G": "不支持"})
            )
        )
        self.assertEqual(before, self.data)
        selection = dict(bindings={"G": [dict(caseId="C1", step=2, assertion="仍未下发")]}, gaps={})
        await self.run_repair(
            judge(
                options(A0="N1"),
                proposal,
                verified("A0"),
                selection,
                verified("G"),
                *point_reviews("p"),
            )
        )
        updated = self.data["acceptanceEvidence"][0]
        self.assertEqual(updated["status"], "mapped")
        self.assertEqual(
            updated["evidence"],
            [
                dict(
                    caseId="a",
                    step=2,
                    assertionId="G.1",
                    assertion="仍未下发",
                    action="2. 刷新状态",
                    expected="2. 仍未下发",
                )
            ],
        )

    async def test_unknown_immutable_duplicate_or_unsupported_insertion_is_invalid(self):
        patch = extension()["insert"]
        pool = {"N1": self.case, "H1": dict(caseId="frozen", original=stored("old"))}
        invalid_choices = [
            extension(quote="虚构"),
            extension(existing="N1"),
            extension(pointId="foreign"),
            *(
                extension(insert={**patch, **change})
                for change in [
                    dict(caseId="H1"),
                    dict(caseId="N9"),
                    dict(afterStep=2),
                    dict(steps=[dict(action="提交", expected="成功")]),
                ]
            ),
        ]
        for choice in invalid_choices:
            bot = judge(options(T0="N1"), *[dict(repairs={"T0": choice})] * 3)
            with self.assertRaises(OutputValidationError):
                await plan_repairs({"T0": dict(blockId="b", pointId="p")}, pool, self.material, bot)

    async def test_unconfirmed_material_is_not_repaired(self):
        self.material["functions"] = [
            dict(sections=[dict(items=[dict(status="unconfirmed", materialBlockIds=["b"])])])
        ]
        bot = AsyncMock()
        await self.run_repair(bot)
        bot.assert_not_awaited()
        self.assertEqual(self.data["reviewIssues"], [self.issue])

    async def test_reuses_library_without_changing_frozen_snapshot_or_creating_case(self):
        self.data["cases"] = []
        library = [stored("saved")]
        before = deepcopy(library)
        bot = judge(
            dict(matches={"T0": ["L1"]}),
            *point_reviews("p"),
        )
        await repair_remaining(self.data, self.points, library, self.material, bot, [self.issue])
        self.assertEqual(library, before)
        self.assertFalse(self.data["cases"])
        self.assertEqual(self.data["historicalCaseFindings"][0]["original"], before[0])
        self.assertEqual(self.data["coverageChecks"][0]["status"], "matched")
        self.assertNotIn("reviewIssues", self.data)

    async def test_cannot_close_a_gap_by_pointing_at_the_same_unmodified_path(self):
        before = deepcopy(self.data)
        bot = judge(
            dict(options={"T0": dict(complete=["N1"], extend=[])}),
            dict(repairs={"T0": dict(existing=None, case=None, reason="不能自证")}),
        )
        await self.run_repair(bot)
        self.assertEqual(self.data, before)

    async def test_timeout_during_independent_verification_keeps_all_evidence(self):
        before = deepcopy(self.data)
        bot = AsyncMock(
            side_effect=[
                json.dumps(options(T0="N1")),
                json.dumps(dict(repairs={"T0": extension()})),
                json.dumps(verified("T0")),
                TimeoutError(),
                TimeoutError(),
            ]
        )
        await self.run_repair(bot)
        self.assertEqual(self.data, before)

    async def test_rejects_new_step_that_would_change_original_point_outcome(self):
        extra = dict(id="q", name="保留状态", materialBlockIds=["b"])
        self.points.append(extra)
        self.case["sourcePoints"].append(dict(stage="case_names", pointId="q"))
        before = deepcopy(self.data)
        bot = judge(
            options(T0="N1"),
            dict(repairs={"T0": extension()}),
            verified("T0"),
            *point_reviews("p", q="破坏已有行为"),
        )
        await self.run_repair(bot)
        self.assertEqual(self.data, before)

    async def test_controlled_preparation_is_additive_and_part_of_the_trial(self):
        self.case["precondition"] = ["1. 等待可用资源"]
        patch = extension()["insert"] | {"preparation": "可在观察等待后恢复资源"}
        answer = extension(insert=patch)
        await self.run_repair(
            judge(options(T0="N1"), dict(repairs={"T0": answer}), verified(T0="资源不可控"))
        )
        self.assertEqual(self.data["cases"][0]["precondition"], ["1. 等待可用资源"])
        await self.run_repair(
            judge(
                options(T0="N1"), dict(repairs={"T0": answer}), verified("T0"), *point_reviews("p")
            )
        )
        self.assertEqual(
            self.data["cases"][0]["precondition"], ["1. 等待可用资源", "2. 可在观察等待后恢复资源"]
        )

    async def test_one_failed_gap_does_not_undo_an_independent_verified_gap(self):
        self.data["cases"].append(fresh("other", "q"))
        self.points.append(dict(id="q", name="回读余额", materialBlockIds=["b"]))
        issue = dict(self.issue, caseIds=["other"], testPointIds=["q"], issue="缺少余额检查")
        self.data["reviewIssues"].append(issue)
        second = extension(insert=dict(extension()["insert"], caseId="N2"))
        await self.run_repair(
            judge(
                options(T0="N1", T1="N2"),
                dict(repairs={"T0": extension(), "T1": second}),
                verified("T0", "T1"),
                *point_reviews("p"),
                *point_reviews(q="余额观察不充分"),
            )
        )
        self.assertEqual(self.data["reviewIssues"], [issue])
        self.assertEqual([len(c["test_steps"]) for c in self.data["cases"]], [2, 1])
        self.assertEqual([c["pointId"] for c in self.data["coverageChecks"]], ["p"])

    async def test_colliding_inserts_cannot_hide_an_unrelated_repair(self):
        self.data["cases"].append(fresh("b", "q"))
        self.points.extend(dict(id=k, name="回读", materialBlockIds=["b"]) for k in ("q", "r"))
        collision = dict(self.issue, testPointIds=["r"], issue="同一候选还有一次修改")
        self.data["reviewIssues"].extend(
            [collision, dict(self.issue, caseIds=["b"], testPointIds=["q"], issue="独立问题")]
        )
        other = extension(insert=dict(extension()["insert"], caseId="N2"))
        await self.run_repair(
            judge(
                options(T0="N1", T1="N1", T2="N2"),
                dict(repairs={"T0": extension(), "T1": extension(insert=None), "T2": other}),
                verified("T0", "T2"),
                *point_reviews("p"),
                *point_reviews("q"),
            )
        )
        self.assertEqual(self.data["reviewIssues"], [collision])
        self.assertEqual([len(c["test_steps"]) for c in self.data["cases"]], [2, 2])

    async def test_a_link_to_a_step_before_the_repair_is_not_proof(self):
        self.data.pop("reviewIssues")
        self.data["acceptanceEvidence"] = [
            dict(
                id="G",
                context="提交",
                action="刷新",
                expected="仍未下发",
                pointIds=["p"],
                materialBlockIds=["b"],
                status="needs_review",
                evidence=[dict(caseId="a", step=1, assertion="仍未下发", reviewReason="未刷新")],
            )
        ]
        before = deepcopy(self.data)
        proposal = dict(repairs={"A0": extension(pointId="p")})
        selection = dict(bindings={"G": [dict(caseId="C1", step=1, assertion="仍未下发")]}, gaps={})
        await self.run_repair(
            judge(options(A0="N1"), proposal, verified("A0"), selection, verified("G"))
        )
        self.assertEqual(before, self.data)

    async def test_unverified_library_hit_is_not_counted_and_can_fall_back_to_insertion(self):
        bot = judge(
            dict(matches={"T0": ["L1"]}),
            *point_reviews(p="只在前置中出现"),
            options(T0="N1"),
            dict(repairs={"T0": extension()}),
            verified("T0"),
            *point_reviews("p"),
        )
        await repair_remaining(
            self.data, self.points, [stored("saved")], self.material, bot, [self.issue]
        )
        self.assertEqual(self.data["historicalCaseFindings"], [])
        self.assertEqual(self.data["cases"][0]["test_steps"][-1], "2. 刷新状态")
        self.assertNotIn("reviewIssues", self.data)

    async def test_model_order_does_not_decide_winner_and_next_candidate_can_recover(self):
        self.data["cases"] = []
        library = [stored("z"), stored("a")]
        for reject_first in (False, True):
            data = deepcopy(self.data)
            bot = judge(
                dict(matches={"T0": ["L1", "L2"]}),
                *(point_reviews(p="缺少回读") if reject_first else []),
                *point_reviews("p"),
            )
            await repair_remaining(data, self.points, library, self.material, bot, [self.issue])
            self.assertEqual(
                [f["caseId"] for f in data["historicalCaseFindings"]],
                ["z" if reject_first else "a"],
            )
            self.assertNotIn("reviewIssues", data)
            self.assertEqual(bot.await_count, 4 if reject_first else 2)

    async def test_append_marks_untouched_prefix_but_sibling_can_still_veto(self):
        self.case["sourcePoints"].append(dict(stage="case_names", pointId="q"))
        self.points.append(dict(id="q", name="原有目标", materialBlockIds=["b"]))
        before = deepcopy(self.data)
        bot = judge(
            options(T0="N1"),
            dict(repairs={"T0": extension()}),
            verified("T0"),
            *point_reviews("p", q="原有覆盖受损"),
        )
        await self.run_repair(bot)
        self.assertEqual(self.data, before)
        self.assertIn('"unchangedThrough": {', bot.await_args_list[-1].args[0])

    async def test_only_bad_quote_is_quarantined_after_retries_and_cannot_claim_insertion(self):
        plan = dict(
            repairs={
                "T0": extension(quote="虚构", insert=dict(extension()["insert"], caseId="N2")),
                "T1": extension(),
            }
        )
        bot = judge(
            options(T0="N2", T1="N1"),
            dict(checks={"T0": {"N1": None}}),
            plan,
            plan,
            plan,
            verified("T1"),
        )
        gaps = {k: dict(blockId="b", pointId="p") for k in plan["repairs"]}
        _, failed = await plan_repairs(
            gaps, {"N1": self.case, "N2": fresh("second", "p")}, self.material, bot
        )
        self.assertEqual(list(failed), ["T0"])
        self.assertEqual(bot.await_count, 6)
        self.assertIn("T0 的 quote", bot.await_args_list[3].args[0])
        self.assertNotIn('"T0"', bot.await_args_list[-1].args[0])
        self.assertNotIn("虚构", bot.await_args_list[-1].args[0])
        self.assertIn('"T1"', bot.await_args_list[-1].args[0])

    async def test_later_schema_error_cannot_recover_old_quote_failure(self):
        plan = dict(
            repairs={
                "T0": extension(quote="虚构", insert=dict(extension()["insert"], caseId="N2")),
                "T1": extension(),
            }
        )
        bot = judge(options(T0="N2", T1="N1"), dict(checks={"T0": {"N1": None}}), plan, plan, {})
        gaps = {k: dict(blockId="b", pointId="p") for k in plan["repairs"]}
        with self.assertRaises(OutputValidationError):
            await plan_repairs(
                gaps, {"N1": self.case, "N2": fresh("second", "p")}, self.material, bot
            )
        self.assertEqual(bot.await_count, 5)

    async def test_retry_only_interrupted_call_then_commit_once(self):
        bot = AsyncMock(
            side_effect=[
                json.dumps(options(T0="N1")),
                json.dumps(dict(repairs={"T0": extension()})),
                json.dumps(verified("T0")),
                ConnectionError(),
                json.dumps(verified("p")),
            ]
        )
        await self.run_repair(bot)
        self.assertEqual(bot.await_count, 5)
        self.assertEqual(bot.await_args_list[-2], bot.await_args_list[-1])
        self.assertNotIn("reviewIssues", self.data)
        self.assertEqual(self.data["cases"][0]["test_steps"], ["1. 提交", "2. 刷新状态"])

    async def test_quote_can_use_another_confirmed_block_but_not_unrelated_or_pending(self):
        self.issue["materialBlockIds"] = ["b", "pending", "second"]
        self.material.update(
            functions=[
                dict(
                    sections=[
                        dict(items=[dict(status="unconfirmed", materialBlockIds=["pending"])])
                    ]
                )
            ]
        )
        for key in ["pending", "unrelated", "second"]:
            self.material["materialBlocks"].append(dict(id=key, content=dict(text="回读状态")))
        bot = judge(
            options(T0="N1"),
            dict(repairs={"T0": extension(quote="回读状态")}),
            verified("T0"),
            *point_reviews("p"),
        )
        await self.run_repair(bot)
        self.assertEqual(self.data["coverageChecks"][0]["blockId"], "second")
        self.assertIn(
            dict(stage="material", pointId="second", assertion=self.points[0]["name"]),
            self.data["cases"][0]["sourcePoints"],
        )
