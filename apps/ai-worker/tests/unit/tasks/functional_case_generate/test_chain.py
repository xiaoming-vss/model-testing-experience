import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from testing_agent_ai_worker.skill_names import SCOPE_SKILL, TEST_POINTS_SKILL
from testing_agent_ai_worker.tasks.functional_case_generate.chain import (
    _build_functional_case_names_body,
    retained_exclusions,
    run_functional_skill_step,
)
from testing_agent_ai_worker.tasks.functional_case_generate.detailed_batches import (
    _build_functional_detailed_case_body,
)
from tests.support.agent import FakeBot
from tests.unit.tasks.functional_case_generate.fixtures import analysis, material, traceable_points


def _reply(message: str) -> str:
    """Answer the current functional stage or its review."""
    if "【冻结材料和范围】" in message:
        return json.dumps(
            {
                "goals": [
                    {
                        "context": "访客",
                        "checks": [{"action": "核对登录", "expected": "展示首页"}],
                        "materialBlockIds": ["B1"],
                    }
                ]
            }
        )
    if "本次审查类型：coverage" in message:
        return json.dumps({"issues": [], "matches": {"G1": ["P1"]}, "excluded": {}})
    if "本次审查类型" in message:
        return json.dumps({"issues": []})
    if f"请先加载本地 skill：{SCOPE_SKILL}" in message:
        return json.dumps(analysis(), ensure_ascii=False)
    return json.dumps(traceable_points(), ensure_ascii=False)


class FunctionalChainPromptTests(unittest.TestCase):
    def test_reviewed_analysis_is_passed_unchanged_to_both_downstream_stages(self) -> None:
        reviewed = json.dumps(analysis(), ensure_ascii=False)
        names = _build_functional_case_names_body(source_text="原始需求", analysis_json=reviewed)
        cases = _build_functional_detailed_case_body(
            source_text="原始需求", requirement_analysis_json=reviewed, case_names_json="{}"
        )
        self.assertEqual(
            names.split("【需求分析结果 JSON】\n\n", 1)[1].split("\n\n【输入版本】", 1)[0], reviewed
        )
        self.assertEqual(
            cases.split("【测试范围风险分析 JSON】\n\n", 1)[1].split("\n\n", 1)[0], reviewed
        )

    def test_run_skill_step_routes_traceable_points_with_independent_reviews(self) -> None:
        bot = FakeBot(_reply)
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "skills/mtx-generate-traceable-test-points/references"
            ref.mkdir(parents=True)
            (ref / "coverage-inventory.md").write_text("推导范围")
            (ref / "design-audit.md").write_text("审查")
            (ref / "independent-review.md").write_text("审查协议")
            result = asyncio.run(
                run_functional_skill_step(
                    input_text=_build_functional_case_names_body(
                        source_text=json.dumps(material(), ensure_ascii=False),
                        analysis_json=json.dumps(analysis(), ensure_ascii=False),
                    ),
                    session_key="task:1",
                    skill_name=TEST_POINTS_SKILL,
                    workspace=tmp,
                    extra_instruction="优先覆盖核心业务链路",
                    from_config=lambda **kwargs: bot,
                )
            )

        self.assertEqual(json.loads(result)["reviewStatus"], "independent_reviewed")
        self.assertEqual(len(bot.calls), 5)
        self.assertEqual(bot.calls[0]["session_key"], "task:1:coverage-inventory")
        self.assertNotIn("核对登录", bot.calls[0]["message"])
        self.assertEqual(bot.calls[1]["session_key"], "task:1:coverage-gaps")
        for i in (0, 1):
            self.assertIn("推导范围", bot.calls[i]["message"])
            self.assertNotIn("逐项核对引用块正文", bot.calls[i]["message"])
        self.assertIn("【本批负责原文块】", bot.calls[0]["message"])
        self.assertIn("【首轮覆盖清单】", bot.calls[1]["message"])
        self.assertNotIn("已采用决定优先于冲突旧描述", bot.calls[3]["message"])
        case_names_message = bot.calls[2]["message"]
        self.assertIn(f"请先加载本地 skill：{TEST_POINTS_SKILL}", case_names_message)
        self.assertIn("test_scope_impact_risk", case_names_message)
        self.assertIn("优先覆盖核心业务链路", case_names_message)
        self.assertIn("核对登录", case_names_message)
        self.assertIn(
            '{"reviewOwner": "platform", "allowConfirmedCriteria": false}', case_names_message
        )
        self.assertEqual(bot.calls[2]["session_key"], "task:1")
        review_sessions = {call["session_key"] for call in bot.calls[3:]}
        self.assertEqual(len(review_sessions), 2)
        self.assertTrue(all(":audit-" in session for session in review_sessions))

    def test_only_explicit_recovery_reopens_a_specific_condition(self):
        excluded = [dict(id=key, exclusionReason="本版不测") for key in ("G1", "G10")]
        self.assertEqual(retained_exclusions(excluded, "不要恢复 G1；核对 G10"), excluded)
        self.assertEqual(retained_exclusions(excluded, "补充边界；恢复 G1"), excluded[1:])

    def test_revision_checks_prior_coverage_without_starting_a_new_inventory(self):
        bot = FakeBot(_reply)
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "skills" / TEST_POINTS_SKILL / "references"
            ref.mkdir(parents=True)
            for name in ("design-audit.md", "independent-review.md"):
                (ref / name).write_text("rules")
            frozen = material()
            frozen["materialBlocks"].append({"id": "U", "content": {"text": "待定正文"}})
            frozen["functions"] = [
                dict(
                    sections=[
                        dict(
                            items=[
                                dict(status="unconfirmed", text="待定描述", materialBlockIds=["U"])
                            ]
                        )
                    ]
                )
            ]
            excluded = dict(
                id="G2",
                context="访客",
                action="注册",
                expected="进入注册页",
                materialBlockIds=["B1"],
                pointIds=[],
                exclusionReason="人工删除测试点 P2",
            )
            previous = traceable_points()["testPoints"]
            previous[0]["materialBlockIds"].append("U")
            previous[0]["name"] = "【登录】验证原有交互"
            raw = asyncio.run(
                run_functional_skill_step(
                    input_text=_build_functional_case_names_body(
                        source_text=json.dumps(frozen), analysis_json=json.dumps(analysis())
                    ),
                    session_key="existing",
                    skill_name=TEST_POINTS_SKILL,
                    workspace=tmp,
                    is_revision=True,
                    point_revision={"instruction": "更新措辞", "previousCriteria": {}},
                    previous_points=previous,
                    previous_criteria=[
                        excluded,
                        {
                            "id": "G1",
                            "context": "访客",
                            "action": "验证原有交互",
                            "expected": "展示首页",
                            "materialBlockIds": ["B1"],
                            "pointIds": ["P1"],
                        },
                    ],
                    from_config=lambda **_: bot,
                )
            )
        message = bot.calls[0]["message"]
        for text in (
            "待定正文",
            "待定描述",
            "unconfirmedBlockIds",
            "unconfirmed",
            "【登录】验证原有交互",
        ):
            self.assertIn(text, message)
        self.assertEqual(json.loads(raw)["reviewStatus"], "independent_reviewed")
        self.assertEqual(len(bot.calls), 3)
        coverage = next(c["message"] for c in bot.calls if ":audit-0-coverage" in c["session_key"])
        self.assertIn("验证原有交互", coverage)
        self.assertEqual(json.loads(raw)["acceptanceCriteria"][0]["pointIds"], ["P1"])
        self.assertEqual(json.loads(raw)["acceptanceCriteria"][1], excluded)
        self.assertNotIn("人工删除测试点", coverage)

    def test_run_skill_step_passes_user_instruction_to_the_scope_skill(self) -> None:
        bot = FakeBot(_reply)

        def fake_from_config(**kwargs):
            return bot

        asyncio.run(
            run_functional_skill_step(
                input_text="登录需求",
                session_key="task:1",
                skill_name="mtx-analyze-functional-requirements",
                extra_instruction="只看功能路径",
                from_config=fake_from_config,
            )
        )

        self.assertEqual(len(bot.calls), 1)
        message = bot.calls[0]["message"]
        self.assertIn("只看功能路径", message)
        self.assertIn("只看功能路径\n\n【输出 JSON Schema】", message)


if __name__ == "__main__":
    unittest.main()
