"""Coverage reconciliation is separate from model format repair."""

import json
import unittest

from testing_agent_ai_worker.skill_names import SCOPE_SKILL
from testing_agent_ai_worker.tasks.functional_case_generate.chain import run_functional_skill_step
from testing_agent_ai_worker.tasks.functional_case_generate.point_drafts import (
    draft_groups,
    group_material,
)
from testing_agent_ai_worker.tasks.functional_case_generate.traceable_review import coverage_hints
from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
    OutputValidationError,
    validate_output,
)
from tests.support.agent import FakeBot

from .fixtures import material, traceable_points
from .test_parallel_points import scope_with_objects


class ScopeClosureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.material = material()
        self.material["materialBlocks"] = [
            dict(id="B1", content="重叠"),
            dict(id="B2", content="遗漏"),
            dict(id="B3", content="无关正文"),
            dict(id="B4", content="确认", sourceId="U"),
        ]
        self.material["sources"] = [dict(id="U", type="user_confirmation")]
        self.scope = scope_with_objects()
        self.scope["testObjects"][1]["sourceBlockIds"] = ["B3"]
        self.scope["nonTestableBlocks"].append(dict(blockId="B4", reason="背景"))

    async def run_scope(self, assignments):
        self.bot = FakeBot(
            lambda prompt: json.dumps(
                dict(assignments=assignments, nonTestableBlocks=[])
                if "仅核销" in prompt
                else self.scope
            )
        )
        return json.loads(
            await run_functional_skill_step(
                input_text=json.dumps(self.material),
                session_key="scope",
                skill_name=SCOPE_SKILL,
                from_config=lambda **_: self.bot,
            )
        )

    async def test_one_incremental_call_receives_only_missing_and_overlapping_text(self):
        with self.assertRaises(ValueError):
            validate_output("requirement_analysis", json.dumps(self.scope), material=self.material)
        result = await self.run_scope([dict(blockId="B2", collection="testObjects", targetId="O1")])
        self.assertEqual(len(self.bot.calls), 2)
        prompt = self.bot.calls[1]["message"]
        self.assertIn("重叠", prompt)
        self.assertIn("遗漏", prompt)
        self.assertNotIn("无关正文", prompt)
        self.assertEqual(result["testObjects"][0]["sourceBlockIds"], ["B1", "B2"])
        self.assertEqual(result["nonTestableBlocks"], [dict(blockId="B4", reason="背景")])

    async def test_incomplete_patch_fails_without_another_call(self):
        with self.assertRaises(OutputValidationError):
            await self.run_scope([])
        self.assertEqual(len(self.bot.calls), 2)

    def test_machine_hints_and_material_boundaries(self):
        self.scope["nonTestableBlocks"] = self.scope["nonTestableBlocks"][1:]
        self.scope["risks"] = [
            dict(id="R", testObjectIds=["O1", "O2"], impactAreaIds=[], sourceBlockIds=["B2"])
        ]
        point = traceable_points()["testPoints"][0]
        point["testObjectIds"] = ["O1"]
        self.assertEqual(
            coverage_hints(self.material, self.scope, [point]),
            dict(
                unreferencedBlocks=["B2", "B3"],
                unreferencedEntries=[dict(testObjectId="O2", entry="登录")],
                unreferencedRisks=["R"],
            ),
        )
        groups = draft_groups(self.scope)
        local = group_material(self.material, self.scope, groups[0])
        self.assertEqual([r["id"] for r in local["materialBlocks"]], ["B1", "B2", "B4"])
        self.assertEqual(local["outline"], [{"id": "B3"}])
        self.assertNotIn("无关正文", str(local))
        shared = group_material(self.material, self.scope, groups[-1])
        self.assertEqual(len(shared["materialBlocks"]), 4)
