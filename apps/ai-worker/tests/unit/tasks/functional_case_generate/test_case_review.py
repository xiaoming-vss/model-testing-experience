"""Exercise planning, isolated review and targeted correction together."""

import json
import unittest
from unittest.mock import AsyncMock

from testing_agent_ai_worker.tasks.functional_case_generate.case_review import adjudicate_duplicates
from testing_agent_ai_worker.tasks.functional_case_generate.detailed_batches import (
    run_functional_detailed_case_batches,
)
from testing_agent_ai_worker.tasks.functional_case_generate.validation import OutputValidationError

from .fixtures import analysis, case, material, traceable_modules
from .test_case_planning import group


class CaseReviewTests(unittest.IsolatedAsyncioTestCase):
    async def replay(self, kind="missing_preparation", *, bad_id=False, unresolved=False):
        self.calls = []
        self.snapshot = {}
        self.repair = None

        async def respond(prompt, *, session_key):
            self.calls.append(session_key)
            if session_key.endswith(":case_planning"):
                return json.dumps({"groups": [group(["P1", "P2"], "A"), group(["P3"], "B")]})
            if ":module:" in session_key:
                module = "A" if '"module": "A"' in prompt else "B"
                if module == "A":
                    self.assertIn("【关联】验证登录", prompt)
                return json.dumps(
                    {
                        "cases": [
                            dict(
                                case(module, module),
                                generationTargetId="P1" if module == "A" else "P3",
                            )
                        ]
                    }
                )
            data = json.JSONDecoder().raw_decode(prompt[prompt.index('{"material":') :])[0]
            if ":case_review:" in session_key:
                if "changedTargetIds" not in data and "全局审查" not in prompt:
                    self.snapshot.update((c["case_module"], c) for c in data["cases"])
                if "全局审查" in prompt or data["cases"][0]["case_module"] == "B":
                    return '{"issues":[]}'
                if data.get("changedTargetIds") and not unresolved:
                    self.assertEqual(data["changedTargetIds"], ["P1"])
                    return '{"issues":[]}'
                issue = {
                    "kind": kind,
                    "testPointIds": ["P1"],
                    "caseIds": ["unknown" if bad_id else data["cases"][0]["case_id"]],
                    "issue": "缺少前提",
                    "suggestion": "补齐",
                    "impact": "无法保存",
                    **{k: v for k, v in data["testPoints"][0].items() if k.endswith("Ids")},
                }
                return json.dumps({"issues": [issue, issue]})
            self.repair = data
            return json.dumps({"cases": [dict(case("修订后", "A"), generationTargetId="P1")]})

        def factory(**_):
            bot = AsyncMock()
            bot.__aenter__.return_value = bot
            bot.run.side_effect = respond
            return bot

        return json.loads(
            await run_functional_detailed_case_batches(
                source_text=json.dumps(material()),
                requirement_analysis_json=json.dumps(analysis()),
                case_names_json=json.dumps(traceable_modules("A", "关联", "B")),
                session_key="run",
                skill_name="cases",
                from_config=factory,
            )
        )

    async def test_partial_repair_preserves_other_module_and_all_mapped_points(self):
        result = await self.replay()
        a, b = result["cases"]
        self.assertEqual([p["pointId"] for p in a["sourcePoints"]], ["P1", "P2"])
        self.assertEqual(a["case_title"], "修订后")
        self.assertEqual(a["case_id"], self.snapshot["A"]["case_id"])
        self.assertEqual(
            b, {k: v for k, v in self.snapshot["B"].items() if k != "generationTargetId"}
        )
        self.assertEqual([t["id"] for t in self.repair["targets"]], ["P1"])
        self.assertEqual(sum(":case_review:" in k for k in self.calls), 5)
        self.assertNotIn("reviewIssues", result)
        self.assertNotIn("historicalCaseFindings", result)

    async def test_issues_survive_once_after_bounded_repair(self):
        result = await self.replay(unresolved=True)
        self.assertEqual(len(result["reviewIssues"]), 1)
        self.assertEqual(sum(":detailed_cases:" in k for k in self.calls), 1)

    async def test_foreign_references_never_reach_repair(self):
        with self.assertRaises(OutputValidationError):
            await self.replay(bad_id=True)
        self.assertIsNone(self.repair)

    async def test_clarification_does_not_guess_a_fix(self):
        with self.assertRaisesRegex(OutputValidationError, "需要补充信息"):
            await self.replay("clarification")
        self.assertIsNone(self.repair)

    async def test_duplicate_decisions_need_a_real_pair_and_do_not_discard_uncertainty(self):
        cases = [
            {"case_id": k, "sourcePoints": [{"pointId": "p" + k}], "case_title": k} for k in "ABCDE"
        ]

        def issue(keys):
            return {
                "kind": "duplicate_candidate",
                "caseIds": list(keys),
                "testPointIds": [],
                "issue": "untrusted-review",
            }

        findings = [issue(k) for k in ["A", "AB", "ABC", "BC", "DE"]]

        async def judge(prompt):
            self.assertNotIn("untrusted-review", prompt)
            return json.dumps(
                {
                    "decisions": [
                        {
                            "groupId": "D1",
                            "relation": "partial",
                            "caseIds": [],
                            "reason": "步骤重合",
                        },
                        {
                            "groupId": "D2",
                            "relation": "equivalent",
                            "caseIds": ["B", "C"],
                            "reason": "同初态动作和结果",
                        },
                        {
                            "groupId": "D3",
                            "relation": "distinct",
                            "caseIds": [],
                            "reason": "独立变化",
                        },
                        {
                            "groupId": "D4",
                            "relation": "uncertain",
                            "caseIds": [],
                            "reason": "证据不足",
                        },
                    ]
                }
            )

        verified = await adjudicate_duplicates(cases, findings, judge)
        self.assertEqual(len(verified), 2)
        self.assertEqual(verified[0]["caseIds"], ["B", "C"])
        self.assertEqual(verified[0]["testPointIds"], ["pB", "pC"])
        self.assertEqual(verified[1], findings[-1])

    async def test_duplicate_review_rejects_foreign_case_ids(self):
        cases = [{"case_id": k, "sourcePoints": []} for k in "AB"]
        issues = [{"kind": "duplicate_candidate", "caseIds": ["A", "B"], "testPointIds": []}]

        async def judge(prompt):
            return json.dumps(
                {
                    "decisions": [
                        {
                            "groupId": "D1",
                            "relation": "equivalent",
                            "caseIds": ["A", "X"],
                            "reason": "重复",
                        }
                    ]
                }
            )

        with self.assertRaises(OutputValidationError):
            await adjudicate_duplicates(cases, issues, judge)
