"""Downloaded drafting rules and phase-specific tool boundaries."""

import json
import tempfile
import unittest
from pathlib import Path

from testing_agent_ai_worker.skill_names import TEST_POINTS_SKILL
from testing_agent_ai_worker.tasks.functional_case_generate.chain import (
    PARALLEL_RULE_FILE,
    POINT_RULE_FILES,
    _build_functional_case_names_body,
    _point_rules,
    run_functional_skill_step,
)
from tests.support.agent import FakeBot
from tests.unit.tasks.functional_case_generate.fixtures import material
from tests.unit.tasks.functional_case_generate.test_chain import _reply
from tests.unit.tasks.functional_case_generate.test_parallel_points import (
    point_output,
    scope_with_objects,
)


class PointRulesTests(unittest.IsolatedAsyncioTestCase):
    def test_published_skill_has_all_drafting_rules(self):
        skill = (
            Path(__file__).resolve().parents[5] / "control-plane/default-skills" / TEST_POINTS_SKILL
        )
        self.assertIsNotNone(_point_rules(skill, True))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workspace = tmp.name
        self.skill = Path(tmp.name) / "skills" / TEST_POINTS_SKILL
        self.unrelated = (
            "design-audit.md",
            "independent-review.md",
            "coverage-inventory.md",
            "coverage-supplement.md",
            "material.schema.json",
            "scope.schema.json",
            "output.schema.json",
        )
        for name in (
            *POINT_RULE_FILES,
            PARALLEL_RULE_FILE,
            *("references/" + n for n in self.unrelated),
        ):
            path = self.skill / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("正文-" + path.name, encoding="utf-8")
        self.calls = {}

    def factory(self, *, config_path, workspace, tools=None):
        def respond(prompt):
            key = bot.calls[-1]["session_key"]
            self.calls[key] = (prompt, tools, (Path(workspace) / "skills").exists())
            if ":draft-" in key:
                index = int(key.rsplit("-", 1)[1])
                return json.dumps(
                    point_output([["O1"], ["O2"], []][index], f"【登录】验证规则{index}")
                )
            if ":audit-0-basis-" in key:
                point = json.loads(prompt.split("【待审内容】\n")[1].split("\n\n")[0])[0]
                issue = {k: v for k, v in point.items() if k.endswith("Ids")}
                issue.update(
                    kind="unsupported",
                    targetType="testPoint",
                    targetId=point["id"],
                    issue="条件不完整",
                    suggestion="修正条件",
                )
                return json.dumps({"issues": [issue]})
            if ":correct-" in key:
                candidate = json.loads(prompt.split("【当前候选】\n")[1].split("\n\n")[0])
                candidate["testPoints"][0]["name"] += "边界"
                return json.dumps(candidate)
            if ":audit-" in key and "-coverage-" in key:
                return _reply(prompt).replace("P1", "tp-1" if "tp-1" in prompt else "P1")
            return _reply(prompt)

        bot = FakeBot(respond)
        return bot

    async def run_chain(self, factory, **kwargs):
        frozen = material()
        frozen["sources"] = [{"id": "S1", "type": "user_confirmation"}]
        frozen["materialBlocks"][0].update(sourceId="S1", content={"text": "用户确认正文"})
        await run_functional_skill_step(
            input_text=_build_functional_case_names_body(
                source_text=json.dumps(frozen),
                analysis_json=json.dumps(scope_with_objects(), ensure_ascii=False),
            ),
            session_key="session",
            skill_name=TEST_POINTS_SKILL,
            workspace=self.workspace,
            extra_instruction="优先核对登录",
            from_config=factory,
            **kwargs,
        )

    async def test_inline_draft_and_correction_share_frozen_inputs(self):
        await self.run_chain(self.factory)
        correction, tools, _ = self.calls["session:correct-0"]
        self.assertEqual(tools, ())
        self.assertIn("【尚未解决的审查意见】", correction)
        self.assertNotIn("正文-parallel-generation.md", correction)
        common = correction.split("【当前候选】")[0].rstrip()
        for name in POINT_RULE_FILES:
            self.assertIn("正文-" + Path(name).name, common)
        for marker in (
            "优先核对登录",
            "effectiveDecisions",
            "用户确认正文",
            "对象2",
            "【独立推导的覆盖清单】",
            "核对登录",
        ):
            self.assertIn(marker, common)
        self.assertNotIn("请先加载本地", common)
        drafts = [v for k, v in self.calls.items() if ":draft-" in k]
        self.assertEqual(len(drafts), 3)
        for prompt, tools, copied in drafts:
            self.assertTrue(prompt.startswith(common))
            self.assertIn("正文-parallel-generation.md", prompt)
            self.assertEqual(tools, ())
            self.assertFalse(copied)
            for name in self.unrelated:
                self.assertNotIn("正文-" + name, prompt)

    async def test_missing_group_rule_keeps_local_skill_loading(self):
        (self.skill / PARALLEL_RULE_FILE).unlink()
        await self.run_chain(self.factory)
        for key, (prompt, tools, copied) in self.calls.items():
            if ":draft-" in key or ":correct-" in key:
                self.assertIn("请先加载本地 skill", prompt)
                self.assertIsNone(tools)
                self.assertTrue(copied)

    async def test_revision_keeps_generate_tools_and_inline_correction_history(self):
        def legacy_factory(*, config_path, workspace):
            return self.factory(config_path=config_path, workspace=workspace)

        await self.run_chain(
            legacy_factory,
            is_revision=True,
            previous_points=[{"id": "P1", "name": "上轮目标"}],
            previous_criteria=[
                dict(
                    id="G1", context="访客", action="登录", expected="首页", materialBlockIds=["B1"]
                ),
                dict(
                    id="G2",
                    context="访客",
                    action="注册",
                    expected="注册页",
                    materialBlockIds=["B1"],
                    pointIds=[],
                    exclusionReason="明确排除",
                ),
            ],
        )
        self.assertIn("请先加载本地 skill", self.calls["session"][0])
        prompt = self.calls["session:correct-0"][0]
        for marker in (
            "正文-SKILL.md",
            "【上轮已排除条件】",
            "明确排除",
            "【上轮测试点回归范围】",
            "上轮目标",
            "【独立推导的覆盖清单】",
        ):
            self.assertIn(marker, prompt)
