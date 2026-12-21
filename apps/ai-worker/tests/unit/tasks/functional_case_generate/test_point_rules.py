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
from tests.unit.tasks.functional_case_generate.fixtures import material, traceable_modules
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
                candidate["testPoints"][0]["title"] += "边界"
                return json.dumps(candidate)
            if ":audit-" in key and "-global_coverage-" in key:
                return _reply(prompt).replace("P1", "tp-1" if "tp-1" in prompt else "P1")
            return _reply(prompt)

        bot = FakeBot(respond)
        return bot

    async def run_chain(self, factory, **kwargs):
        frozen = material()
        frozen["sources"] = [{"id": "S1", "type": "user_confirmation"}]
        frozen["materialBlocks"][0].update(sourceId="S1", content={"text": "用户确认正文"})
        return await run_functional_skill_step(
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
        ):
            self.assertIn(marker, common)
        self.assertNotIn("请先加载本地", common)
        drafts = [v for k, v in self.calls.items() if ":draft-" in k]
        self.assertEqual(len(drafts), 3)
        for prompt, tools, copied in drafts:
            self.assertIn("优先核对登录", prompt)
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

    async def test_revision_keeps_generate_tools_and_isolates_inline_correction(self):
        previous = traceable_modules("上轮目标")
        await self.run_chain(
            self.factory,
            point_revision=dict(
                instruction="确认登录", previous=previous, attachment_note="附件提示"
            ),
        )
        initial, tools, _ = self.calls["session"]
        self.assertIsNone(tools)
        self.assertIn("请先加载本地 skill", initial)
        prompt, tools, _ = self.calls["session:correct-0"]
        self.assertEqual(tools, ())
        self.assertIn("正文-SKILL.md", prompt)
        self.assertIn("确认登录", prompt)
        for marker in ("上轮目标", "附件提示", "【当前阶段产物】", "【本轮优化要求】"):
            self.assertIn(marker, initial)
            self.assertNotIn(marker, prompt)

    async def test_classification_includes_siblings_for_module_only_changes(self):
        original = traceable_modules("会话", "会话", "登录", "权限")
        first, sibling, destination, unrelated = original["testPoints"]
        for index, point in enumerate(original["testPoints"], 21):
            point["id"] = f"tp-{index}"
            point["assertions"][0]["id"] = f"tp-{index}.a1"
        sibling["title"] = "验证会话续期"
        issue = dict(
            kind="classification",
            targetType="testPoint",
            targetId="tp-21",
            issue="会话与登录同义",
            suggestion="统一为登录",
            **{k: v for k, v in first.items() if k.endswith("Ids")},
        )
        corrections = []

        def respond(prompt):
            key = bot.calls[-1]["session_key"]
            if ":audit-" in key:
                return json.dumps({"issues": [issue] if ":audit-0-global_coverage-" in key else []})
            if ":correct-" in key:
                corrections.append(prompt)
                patch = [dict(p, module="登录") for p in (first, sibling)]
                if len(corrections) == 1:
                    patch[1]["title"] += "误改"
                return json.dumps(dict(original, testPoints=patch))
            return json.dumps(original)

        bot = FakeBot(respond)
        result = json.loads(
            await self.run_chain(
                lambda **_: bot, point_revision=dict(instruction="核对入口", previous=original)
            )
        )
        local = json.JSONDecoder().raw_decode(corrections[0].split("【当前候选】\n")[1])[0]
        self.assertIn(sibling, local["testPoints"])
        self.assertNotIn(unrelated, local["testPoints"])
        self.assertIn("只允许修改 module", corrections[0])
        self.assertEqual(len(corrections), 2)
        self.assertIn("原样保留未被意见指向的测试点：tp-22", corrections[1])
        self.assertEqual(
            result["testPoints"],
            [dict(first, module="登录"), dict(sibling, module="登录"), destination, unrelated],
        )
