"""Revision reviews must not repeat checks for unrelated, unchanged points."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from testing_agent_ai_worker.tasks.functional_case_generate.traceable_review import (
    generate_traceable_points,
)
from testing_agent_ai_worker.tasks.functional_case_generate.validation import OutputValidationError
from tests.unit.tasks.functional_case_generate.fixtures import traceable_modules


class IncrementalReviewTest(unittest.IsolatedAsyncioTestCase):
    async def run_review(self, revise, *, followup=None, issue_kind="unsupported"):
        original = traceable_modules(*(f"模块{i}" for i in range(21)))
        for index, point in enumerate(original["testPoints"], 1):
            point["materialBlockIds"] = [f"B{index}"]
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
                        if f"-{target_phase}-0" in phase
                        or (target_phase == "coverage" and "-coverage-" in phase)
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

    async def test_only_changed_basis_and_related_coverage_are_rechecked(self):
        def revise(value):
            value["testPoints"][0]["name"] += "边界"
            return value

        result, seen = await self.run_review(revise)
        self.assertEqual(result["reviewStatus"], "independent_reviewed")
        audits = {k: v for k, v in seen.items() if k.startswith("audit-1-")}
        self.assertEqual(len(audits), 2)
        self.assertIn("本次审查模式：full", seen["audit-0-basis-0"])
        for prompt in audits.values():
            self.assertIn("本次审查模式：incremental", prompt)
            self.assertNotIn("【模块20】验证登录", prompt)
        basis = next(v for k, v in audits.items() if "-basis-" in k)
        self.assertIn("【模块0】验证登录边界", basis)
        self.assertNotIn('"id": "P2"', basis)

    async def test_unchanged_revision_stops_and_preserves_issues(self):
        result, seen = await self.run_review(lambda value: value)
        self.assertEqual(result["reviewStatus"], "independent_review_failed")
        self.assertEqual(result["reviewIssues"][0]["targetId"], "P1")
        self.assertEqual(len([key for key in seen if key.startswith("correct")]), 1)
        self.assertFalse(any(key.startswith("audit-1-") for key in seen))

    async def test_deletion_is_reviewed_for_lost_coverage(self):
        def revise(value):
            value["testPoints"].pop(0)
            return value

        result, seen = await self.run_review(revise)
        self.assertEqual(result["reviewStatus"], "independent_reviewed")
        self.assertFalse(any(key.startswith("audit-1-basis") for key in seen))
        coverage = next(v for k, v in seen.items() if k.startswith("audit-1-coverage"))
        change_json = coverage.split("【平台限定的增量复核范围】\n", 1)[1]
        change, _ = json.JSONDecoder().raw_decode(change_json)
        changed_points = change["changes"]["testPoints"]
        self.assertEqual([point["id"] for point in changed_points["before"]], ["P1"])
        self.assertEqual(changed_points["after"], [])
        self.assertNotIn("【模块20】验证登录", coverage)

    async def test_new_points_addressing_missing_issue_receive_basis_review(self):
        def revise(value):
            point = copy.deepcopy(value["testPoints"][0])
            point.update(id="P22", name="【模块0】验证新增边界")
            value["testPoints"].append(point)
            return value

        result, seen = await self.run_review(revise, issue_kind="missing")
        self.assertEqual(result["reviewStatus"], "independent_reviewed")
        basis = next(v for k, v in seen.items() if k.startswith("audit-1-basis"))
        self.assertIn('"id": "P22"', basis)
        self.assertNotIn('"id": "P21"', basis)

    async def test_out_of_scope_review_target_is_rejected(self):
        def revise(value):
            value["testPoints"][0]["name"] += "边界"
            return value

        def followup(prompt, phase):
            if "-coverage-" not in phase:
                return {"issues": []}
            return {
                "issues": [
                    {
                        "kind": "unsupported",
                        "targetType": "testPoint",
                        "targetId": "P21",
                        "issue": "越界意见",
                        "suggestion": "修改",
                        "materialBlockIds": ["B21"],
                        "testObjectIds": [],
                        "impactAreaIds": [],
                        "riskIds": [],
                        "materialQuestionIds": [],
                        "scopeQuestionIds": [],
                    }
                ]
            }

        with self.assertRaises(OutputValidationError):
            await self.run_review(revise, followup=followup)

    async def test_old_and_new_references_include_related_points_in_coverage_only(self):
        def revise(value):
            value["testPoints"][0]["materialBlockIds"] = ["B2"]
            return value

        result, seen = await self.run_review(revise)
        self.assertEqual(result["reviewStatus"], "independent_reviewed")
        coverage = next(v for k, v in seen.items() if k.startswith("audit-1-coverage"))
        self.assertIn("【模块1】验证登录", coverage)
        self.assertIn('"B1"', coverage)
        self.assertIn('"B2"', coverage)
        basis = next(v for k, v in seen.items() if k.startswith("audit-1-basis"))
        self.assertNotIn("【模块1】验证登录", basis)

    async def test_reordering_points_does_not_restart_review(self):
        def revise(value):
            value["testPoints"].reverse()
            return value

        result, seen = await self.run_review(revise)
        self.assertEqual(result["reviewStatus"], "independent_review_failed")
        self.assertFalse(any(key.startswith("audit-1-") for key in seen))

    async def test_gap_only_correction_does_not_restart_review(self):
        def revise(value):
            value["coverageGaps"] = [
                {
                    "id": "G1",
                    "description": "缺少依据",
                    "blockedCoverage": "待确认范围",
                    **{k: [] for k in value["testPoints"][0] if k.endswith("Ids")},
                }
            ]
            return value

        result, seen = await self.run_review(revise)
        self.assertEqual(result["coverageGaps"], [])
        self.assertEqual(result["reviewStatus"], "independent_review_failed")
        self.assertEqual(result["reviewIssues"][0]["targetId"], "P1")
        self.assertFalse(any(key.startswith("audit-1-") for key in seen))

    async def test_rewording_same_finding_stops_without_second_correction(self):
        def revise(value):
            value["testPoints"][0]["name"] += "边界"
            return value

        def followup(prompt, phase):
            if "-basis-" not in phase:
                return {"issues": []}
            refs = {
                k: v
                for k, v in traceable_modules("模块0")["testPoints"][0].items()
                if k.endswith("Ids")
            }
            return {
                "issues": [
                    dict(
                        refs,
                        kind="unsupported",
                        targetType="testPoint",
                        targetId="P1",
                        issue="边界仍无依据",
                        suggestion="核对条件",
                    )
                ]
            }

        result, seen = await self.run_review(revise, followup=followup)
        self.assertEqual(result["reviewStatus"], "independent_review_failed")
        self.assertNotIn("correct-1", seen)

    async def test_local_basis_cannot_report_missing_and_retries_only_that_call(self):
        counts = {}

        def revise(value):
            value["testPoints"][0]["name"] += "修改"
            return value

        def followup(prompt, phase):
            counts[phase] = counts.get(phase, 0) + 1
            if "-basis-" in phase and counts[phase] == 1:
                refs = {
                    k: v
                    for k, v in traceable_modules("模块0")["testPoints"][0].items()
                    if k.endswith("Ids")
                }
                return {
                    "issues": [
                        dict(
                            refs,
                            kind="missing",
                            targetType="missing",
                            targetId=None,
                            issue="未见其他模块",
                            suggestion="误报覆盖缺口",
                        )
                    ]
                }
            if "-basis-" in phase:
                self.assertIn("独立审查的问题类型与审查阶段不符", prompt)
            return {"issues": []}

        result, _ = await self.run_review(revise, followup=followup)
        self.assertEqual(sorted(counts.values()), [1, 2])
        self.assertEqual(result["reviewStatus"], "independent_reviewed")
