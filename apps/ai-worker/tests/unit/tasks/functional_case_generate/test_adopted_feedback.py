"""Confirmation, branch and risk checks using unrelated business domains."""

import json
import unittest
from unittest.mock import AsyncMock, patch

from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.tasks.adopted_feedback import (
    feedback_digest,
    functional_material,
    resolve_feedback,
)
from testing_agent_ai_worker.tasks.functional_case_generate.coverage import risk_findings
from testing_agent_ai_worker.tasks.functional_case_generate.validation import validate_output
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .fixtures import analysis, material


def item(kind, text):
    return dict(kind=kind, quote=text, statement=text)


class TestFeedback(unittest.IsolatedAsyncioTestCase):
    async def test_replacement_is_scoped_and_nonbusiness_feedback_removed(self):
        records = {
            "F1": dict(text="允许退款，退货需登记。"),
            "F2": dict(text="已发货不可退款，标题简短。"),
        }
        answer = {
            "items": {
                "F1": [item("superseded", "允许退款"), item("fact", "退货需登记")],
                "F2": [item("fact", "已发货不可退款"), item("ignore", "标题简短")],
            }
        }
        generate = AsyncMock(return_value=json.dumps(answer))
        decisions = await resolve_feedback(records, generate)
        self.assertEqual([x["statement"] for x in decisions], ["退货需登记", "已发货不可退款"])

    async def test_missing_or_fabricated_answer_requires_repair(self):
        rows = {"F1": dict(text="不关注外观")}
        responses = [{}, {"F1": [item("fact", "禁止退款")]}, {"F1": [item("scope", "不关注外观")]}]
        generate = AsyncMock(side_effect=[json.dumps(dict(items=x)) for x in responses])
        self.assertEqual((await resolve_feedback(rows, generate))[0]["kind"], "scope")
        self.assertEqual(generate.await_count, 3)

    async def test_question_suggestion_is_not_an_answer(self):
        records = {"F1": dict(text="【Q1】审批通过就立即生效？\n答复：次日生效")}
        generate = AsyncMock(
            side_effect=[
                json.dumps({"items": {"F1": [item("fact", text)]}})
                for text in ("立即生效", "次日生效")
            ]
        )
        rows = await resolve_feedback(records, generate)
        self.assertEqual(rows[0]["statement"], "次日生效")

    async def test_conflict_has_no_silent_winner(self):
        row = item("conflict", "无法判定")
        with self.assertRaises(UserFacingError):
            await resolve_feedback(
                {"F1": dict(text=row["quote"])},
                AsyncMock(return_value=json.dumps(dict(items={"F1": [row]}))),
            )

    @patch("testing_agent_ai_worker.tasks.adopted_feedback.resolve_for_task")
    def test_downstream_checks_material_version(self, resolve):
        history = [dict(id="A", stage="detailed_cases", text="不关注外观")]
        data = material()
        data["sources"] = [
            dict(type="user_confirmation", id="confirmed-" + feedback_digest(history))
        ]
        text = json.dumps(data)
        args = dict(workspace=None, config_path=None, session_key="S")
        self.assertEqual(functional_material(text, history, **args), text)
        self.assertEqual(functional_material(text, [], **args), text)
        resolve.assert_not_called()
        resolve.return_value = [item("scope", "不关注外观")]
        enhanced = json.loads(functional_material(text, history + history, **args))
        self.assertEqual(enhanced.pop("effectiveDecisions"), resolve.return_value)
        self.assertEqual(enhanced, data)

    def test_scope_must_carry_confirmations(self):
        data = material()
        data["sources"] = [dict(type="user_confirmation", id="confirmed-1")]
        data["materialBlocks"][0]["sourceId"] = "confirmed-1"
        scope = analysis()
        with self.assertRaises(ModelContractError):
            validate_output("requirement_analysis", json.dumps(scope), material=data)
        scope["testObjects"] = [
            dict(
                id="O",
                name="退款",
                type="规则",
                description="未发货可退款",
                basisStatus="confirmed",
                sourceBlockIds=["B1"],
            )
        ]
        validate_output("requirement_analysis", json.dumps(scope), material=data)

    def test_risk_must_have_disposition_and_valid_target(self):
        risks = [dict(id="R", sourceBlockIds=["B1"])]

        def check(matches, exclusions=None):
            return risk_findings(
                dict(riskMatches=matches, riskExclusions=exclusions or {}), risks, [dict(id="P")]
            )

        self.assertEqual(check({"R": ["P"]}), [])
        self.assertEqual(check({}, {"R": "已明确排除"}), [])
        self.assertEqual(check({"R": []})[0]["riskIds"], ["R"])
        for value in ({}, {"R": ["other"]}, {"R": ["P", "P"]}):
            with self.assertRaises(ModelContractError):
                check(value)

    async def test_final_gap_marks_only_linked_goal_and_never_rewrites_steps(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.target_audit import (
            audit_targets,
        )

        c = dict(
            case_id="c",
            sourcePoints=[dict(stage="case_names", pointId="P")],
            precondition=[],
            test_steps=["1. 取消付款"],
            expected_results=["1. 余额不变"],
        )
        row = dict(status="mapped", pointIds=["P"], evidence=[dict(caseId="c")])
        content = dict(
            cases=[c],
            acceptanceEvidence=[
                row,
                dict(status="mapped", pointIds=["R"], evidence=[dict(caseId="c")]),
            ],
        )
        points = [dict(id="P", name="付款失败后余额不变", materialBlockIds=["B"])]
        judge = AsyncMock(
            side_effect=[
                json.dumps(dict(verified=[], gaps={})),
                json.dumps(dict(verified=[], gaps={"P": "C1 未实际触发失败"})),
                json.dumps(dict(verified=[], gaps={"P": "C1 未执行失败分支"})),
            ]
        )
        await audit_targets(content, points, judge)
        self.assertEqual(judge.await_count, 3)
        self.assertEqual(row["status"], "needs_review")
        self.assertEqual(content["acceptanceEvidence"][1]["status"], "mapped")
        self.assertEqual(content["reviewIssues"][0]["testPointIds"], ["P"])
        self.assertNotIn("C1", content["reviewIssues"][0]["issue"])
        self.assertEqual(c["test_steps"], ["1. 取消付款"])
        with self.assertRaises(ModelContractError):
            await audit_targets(dict(cases=[]), points, judge)
