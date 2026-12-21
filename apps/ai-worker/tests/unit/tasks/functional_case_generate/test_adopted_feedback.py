"""Confirmation, branch and risk checks using unrelated business domains."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.tasks.adopted_feedback import (
    feedback_digest,
    functional_material,
    resolve_feedback,
    resolve_for_task,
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
        decisions = await resolve_feedback(records, generate, rules="反馈技能")
        self.assertEqual([c.args[1] for c in generate.await_args_list], ["extract", "verify"])
        for call in generate.await_args_list:
            prompt, mode = call.args
            self.assertTrue(prompt.startswith("反馈技能\n\n"))
            data = json.JSONDecoder().raw_decode(prompt.split("\n\n", 1)[1])[0]
            self.assertEqual(data["mode"], mode)
            self.assertEqual(data["records"], records)
            self.assertEqual(data.get("draft"), answer if mode == "verify" else None)
        self.assertEqual([x["statement"] for x in decisions], ["退货需登记", "已发货不可退款"])

    async def test_missing_or_fabricated_answer_requires_repair(self):
        rows = {"F1": dict(text="不关注外观")}
        responses = [{}, {"F1": [item("fact", "禁止退款")]}, {"F1": [item("scope", "不关注外观")]}]
        generate = AsyncMock(side_effect=[json.dumps(dict(items=x)) for x in responses])
        self.assertEqual(
            (await resolve_feedback(rows, generate, rules="反馈技能"))[0]["kind"], "scope"
        )
        self.assertEqual(generate.await_count, 3)

    async def test_question_suggestion_is_not_an_answer(self):
        records = {"F1": dict(text="【Q1】审批通过就立即生效？\n答复：次日生效")}
        generate = AsyncMock(
            side_effect=[
                json.dumps({"items": {"F1": [item("fact", text)]}})
                for text in ("立即生效", "次日生效")
            ]
        )
        rows = await resolve_feedback(records, generate, rules="反馈技能")
        self.assertEqual(rows[0]["statement"], "次日生效")

    async def test_conflict_has_no_silent_winner(self):
        row = item("conflict", "无法判定")
        with self.assertRaises(UserFacingError):
            await resolve_feedback(
                {"F1": dict(text=row["quote"])},
                AsyncMock(return_value=json.dumps(dict(items={"F1": [row]}))),
                rules="反馈技能",
            )

    @patch("testing_agent_ai_worker.tasks.adopted_feedback.create_agent")
    def test_task_uses_downloaded_rules_only_and_disables_tools(self, factory):
        workspace = Path(self.enterContext(tempfile.TemporaryDirectory()))
        options = dict(workspace=workspace, config_path=None, session_key="attempt")
        records = [dict(stage="case_names", text="允许退款")]
        self.assertEqual(resolve_for_task([], **options), [])
        with self.assertRaisesRegex(UserFacingError, "mtx-resolve-adopted-feedback"):
            resolve_for_task(records, **options)
        factory.assert_not_called()
        path = workspace / "skills" / "mtx-resolve-adopted-feedback" / "SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text("平台发布的反馈规则", encoding="utf-8")
        bot = AsyncMock()
        factory.return_value = bot
        bot.__aenter__.return_value = bot
        bot.run.return_value = json.dumps({"items": {"F1": [item("fact", "允许退款")]}})
        result = resolve_for_task(records, **options)
        self.assertEqual(result[0]["origin"], "F1")
        self.assertEqual(factory.call_args.kwargs["tools"], ())
        self.assertTrue(bot.run.await_args.args[0].startswith("平台发布的反馈规则\n\n"))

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
