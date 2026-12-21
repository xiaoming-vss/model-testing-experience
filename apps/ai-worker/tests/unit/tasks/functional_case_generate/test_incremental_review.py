"""Revision reviews must not repeat checks for unrelated, unchanged points."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from testing_agent_ai_worker.tasks.functional_case_generate.traceable_review import (
    generate_traceable_points,
)
from tests.unit.tasks.functional_case_generate.fixtures import traceable_modules


class IncrementalReviewTest(unittest.IsolatedAsyncioTestCase):
    async def run_review(self, revise, *, followup=None, issue_kind="unsupported"):
        original = traceable_modules(*(f"模块{i}" for i in range(21)))
        for index, point in enumerate(original["testPoints"], 1):
            point["assertions"][0]["materialBlockIds"] = point["materialBlockIds"] = [f"B{index}"]
        issue = {
            "kind": issue_kind,
            "targetType": "missing" if issue_kind == "missing" else "testPoint",
            "targetId": None if issue_kind == "missing" else "P1",
            "issue": "需要核对 B1 的边界",
            "suggestion": "补充边界",
            **{k: v for k, v in original["testPoints"][0].items() if k.endswith("Ids")},
        }
        revised = revise(copy.deepcopy(original))
        seen = {}

        async def generate(prompt, phase):
            seen[phase] = prompt
            if phase == "generate":
                return json.dumps(original)
            if phase.startswith("correct"):
                return json.dumps(revised)
            if phase.startswith("audit-0-"):
                target_phase = "coverage" if issue_kind == "missing" else "basis"
                return json.dumps(
                    {
                        "issues": [issue]
                        if target_phase in phase
                        or (target_phase == "coverage" and "-global_coverage-" in phase)
                        else []
                    }
                )
            return json.dumps(followup(prompt, phase) if followup else {"issues": []})

        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "skills/test/references"
            ref.mkdir(parents=True)
            for name in ("design-audit.md", "independent-review.md"):
                (ref / name).write_text("review rules")
            result = await generate_traceable_points(
                generation_input="frozen input",
                material={
                    "materialBlocks": [{"id": f"B{i}"} for i in range(1, 22)],
                    "questions": [],
                },
                scope={"testObjects": [], "impactAreas": [], "risks": [], "openQuestions": []},
                workspace=tmp,
                generate=generate,
                skill_name="test",
            )
        return json.loads(result), seen

    async def test_recheck_is_limited_to_changed_points_and_stops_after_one_correction(self):
        def revise(value):
            value["testPoints"][0]["title"] += "边界"
            value["testPoints"] = value["testPoints"][:1]
            return value

        def followup(prompt, phase):
            self.assertEqual(phase, "audit-1-targeted-0")
            self.assertNotIn('"id": "P2"', prompt)
            point = json.JSONDecoder().raw_decode(prompt.split("【待审内容】\n")[1])[0][0]
            return {
                "issues": [
                    dict(
                        kind="granularity",
                        targetType="assertion",
                        targetId="P1.a1",
                        issue="仍需拆分",
                        suggestion="拆分",
                        **{k: v for k, v in point.items() if k.endswith("Ids")},
                    )
                ]
            }

        result, seen = await self.run_review(revise, followup=followup)
        self.assertEqual(len(result["testPoints"]), 21)
        self.assertEqual(result["reviewStatus"], "independent_review_failed")
        self.assertEqual(result["reviewIssues"][0]["targetId"], "P1.a1")
        self.assertEqual(len(seen), 5)

    async def test_missing_issue_and_new_point_are_rechecked_together(self):
        def revise(value):
            point = value["testPoints"][0]
            point.update(id="P22", title="新增入口")
            point["assertions"][0]["id"] = "P22.a1"
            value["testPoints"] = [point]
            return value

        result, seen = await self.run_review(revise, issue_kind="missing")
        prompt = seen["audit-1-targeted-0"]
        self.assertIn("需要核对 B1 的边界", prompt)
        self.assertIn("新增入口", prompt)
        self.assertNotIn('"id": "P1"', prompt)
        self.assertEqual(len(result["testPoints"]), 22)
        self.assertEqual(result["reviewStatus"], "independent_reviewed")

    async def test_unchanged_candidate_preserves_unresolved_issue(self):
        result, seen = await self.run_review(lambda value: value)
        self.assertEqual(result["reviewStatus"], "independent_review_failed")
        self.assertEqual(result["reviewIssues"][0]["targetId"], "P1")
        self.assertNotIn("audit-1-targeted-0", seen)
