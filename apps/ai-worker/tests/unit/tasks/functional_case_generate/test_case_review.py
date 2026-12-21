"""Exercise planning, isolated review and targeted correction together."""

import json
import unittest
from unittest.mock import AsyncMock

from testing_agent_ai_worker.tasks.functional_case_generate.detailed_batches import (
    run_functional_detailed_case_batches,
)
from testing_agent_ai_worker.tasks.functional_case_generate.validation import OutputValidationError

from .fixtures import analysis, case, material, traceable_modules, verified_review
from .test_case_planning import group


class CaseReviewTests(unittest.IsolatedAsyncioTestCase):
    async def replay(self, kind="missing_preparation", *, bad_id=False):
        self.calls = []
        self.snapshot = {}
        self.repair = None
        self.tools = []

        async def respond(prompt, *, session_key):
            self.calls.append(session_key)
            if session_key.endswith(":case_planning"):
                return json.dumps({"groups": [group(["P1", "P2"], "A"), group(["P3"], "B")]})
            if ":module:" in session_key:
                module = "A" if '"module": "A"' in prompt else "B"
                if module == "A":
                    self.assertIn("验证关联登录", prompt)
                return json.dumps(
                    {
                        "cases": [
                            dict(
                                case(module, module),
                                assertionSteps={"P1.a1": 1, "P2.a1": 1}
                                if module == "A"
                                else {"P3.a1": 1},
                                generationTargetId="P1" if module == "A" else "P3",
                            )
                        ]
                    }
                )
            data = json.JSONDecoder().raw_decode(prompt[prompt.index('{"material":') :])[0]
            if ":case_review:" in session_key or ":evidence_review:" in session_key:
                if data["reviewScope"] != "global":
                    self.snapshot.update((c["case_module"], c) for c in data["cases"])
                if data["reviewScope"] == "global" or data["cases"][0]["case_module"] == "B":
                    return verified_review(prompt)
                issue = {
                    "kind": kind,
                    "testPointIds": ["P1"],
                    "caseIds": ["unknown" if bad_id else data["cases"][0]["case_id"]],
                    "issue": "缺少前提",
                    "suggestion": "补齐",
                    "impact": "无法保存",
                    **{k: v for k, v in data["testPoints"][0].items() if k.endswith("Ids")},
                }
                return verified_review(prompt, [issue, issue])
            self.repair = data
            return json.dumps(
                {
                    "cases": [
                        dict(
                            case("修订后", "A"),
                            generationTargetId="P1",
                            assertionSteps={"P1.a1": 1, "P2.a1": 1},
                        )
                    ]
                }
            )

        def factory(**_):
            self.tools.append(_.get("tools"))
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
        self.snapshot["B"]["stepIds"] = ["S1"]
        self.assertEqual(
            b,
            {
                k: v
                for k, v in self.snapshot["B"].items()
                if k not in ("generationTargetId", "assertionSteps")
            },
        )
        self.assertEqual([t["id"] for t in self.repair["targets"]], ["P1"])
        self.assertEqual(self.tools.count(()), 4)
        self.assertEqual(
            sum(":case_review:" in k or ":evidence_review:" in k for k in self.calls), 4
        )
        self.assertEqual(result["reviewIssues"][0]["caseIds"], [a["case_id"]])
        self.assertNotIn("historicalCaseFindings", result)

    async def test_issues_survive_once_after_bounded_repair(self):
        result = await self.replay()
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
