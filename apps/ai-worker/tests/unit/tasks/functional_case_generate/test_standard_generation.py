"""Contract and call budget for generation from approved points."""

import json
import unittest
from collections import Counter
from unittest.mock import AsyncMock

from testing_agent_ai_worker.skill_names import CASE_REVIEW_SKILL, DETAILED_CASES_SKILL
from testing_agent_ai_worker.tasks.functional_case_generate.detailed_batches import (
    run_functional_detailed_case_batches,
)
from testing_agent_ai_worker.tasks.functional_case_generate.step_evidence import build_evidence
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .fixtures import analysis, case, material, traceable_modules
from .test_step_evidence import criterion


class StandardGenerationTests(unittest.IsolatedAsyncioTestCase):
    def test_only_criterion_pending_while_another_point_has_no_criteria(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.point_disputes import (
            PointDisputes,
        )

        goal = criterion("G1", "保存", "成功")
        artifact = {**traceable_modules("甲", "乙"), "acceptanceCriteria": [goal]}
        disputes = PointDisputes(artifact, {"P1": {"pointId": "P1"}})
        self.assertEqual(disputes.active(artifact)["acceptanceCriteria"], [])
        content = {"cases": [{"sourcePoints": [{"stage": "case_names", "pointId": "P2"}]}]}
        disputes.attach(content)
        self.assertEqual(content["acceptanceEvidence"], [dict(goal, status="pending", evidence=[])])

    async def test_approved_points_need_only_writers_and_one_review_round(self):
        points = traceable_modules("甲", "乙")
        points["testPoints"][0]["id"] = "tp-11"
        points["testPoints"][1]["id"] = "tp-22"
        points["acceptanceCriteria"] = [
            dict(criterion(f"G{i}", "登录", "展示首页"), pointIds=[p["id"]])
            for i, p in enumerate(points["testPoints"], 1)
        ]
        calls = Counter()

        async def run(prompt, *, session_key):
            self.assertNotIn("勿臆测", prompt)
            self.assertNotIn("心跳超时", prompt)
            self.assertNotIn("下方是冻结依据", prompt)
            self.assertNotIn("未选择的历史用例", prompt)
            if ":module:" in session_key:
                self.assertIn(DETAILED_CASES_SKILL, prompt)
                calls["write"] += 1
                targets = json.JSONDecoder().raw_decode(prompt.split("【本批生成目标】\n")[1])[0]
                (target,) = targets
                row = dict(
                    case(module=target["module"]),
                    generationTargetId=target["id"],
                    criterionSteps={target["criteria"][0]["id"]: 1},
                )
                return json.dumps({"cases": [row]})
            self.assertIn(CASE_REVIEW_SKILL, prompt)
            payload = json.JSONDecoder().raw_decode(prompt[prompt.index('{"material":') :])[0]
            calls[payload["reviewScope"]] += 1
            if payload["reviewScope"] == "global":
                self.assertEqual(len(payload["cases"]), 2)
                return '{"issues":[]}'
            return json.dumps(
                dict(
                    issues=[],
                    verifiedCriteria=list(payload["cases"][0]["criterionSteps"]),
                    triggerSteps=[1],
                )
            )

        def factory(**_):
            bot = AsyncMock()
            bot.__aenter__.return_value = bot
            bot.run.side_effect = run
            return bot

        output = json.loads(
            await run_functional_detailed_case_batches(
                source_text=json.dumps(dict(material(), effectiveDecisions=[{"id": "D"}])),
                requirement_analysis_json=json.dumps(analysis()),
                case_names_json=json.dumps(points),
                history_planning={"currentCases": [{"title": "未选择的历史用例"}]},
                session_key="test",
                skill_name=DETAILED_CASES_SKILL,
                from_config=factory,
            )
        )
        self.assertEqual(calls, {"write": 2, "module": 2, "global": 1})
        self.assertEqual(output["historicalCaseFindings"], [])
        self.assertEqual(
            [c["sourcePoints"][0]["pointId"] for c in output["cases"]], ["tp-11", "tp-22"]
        )
        for item in output["acceptanceEvidence"]:
            self.assertEqual(item["status"], "mapped")
            self.assertEqual(item["evidence"][0]["assertionId"], item["id"] + ".1")

    def test_point_only_issue_flags_evidence_and_retired_cases_cannot_cover_it(self):
        goal = criterion("G1", "提交", "成功")
        refs = [{"stage": "case_names", "pointId": "P1"}]
        rows = [
            dict(case(), case_id=key, sourcePoints=refs, criterionSteps={"G1": 1})
            for key in ("a", "b")
        ]
        (evidence,) = build_evidence([goal], rows, [], [{"testPointIds": ["P1"], "caseIds": []}])
        self.assertEqual(evidence["status"], "needs_review")
        self.assertEqual([link["assertionId"] for link in evidence["evidence"]], ["G1.1", "G1.2"])
        with self.assertRaises(ModelContractError):
            build_evidence(
                [goal], [], [dict(caseId="x", decision="invalidate", pointRefs=refs)], []
            )

    async def test_disputed_point_does_not_rewrite_its_module_sibling(self):
        import tempfile
        from pathlib import Path

        from testing_agent_ai_worker.tasks.functional_case_generate.batch_checkpoint import (
            BatchCheckpoint,
        )
        from testing_agent_ai_worker.tasks.functional_case_generate.point_disputes import (
            RecheckPoints,
        )
        from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
            ValidationContext,
            context,
        )

        from .fixtures import traceable_modules

        writes = []

        async def run(prompt, *, session_key):
            if ":module:" in session_key:
                targets = json.JSONDecoder().raw_decode(prompt.split("【本批生成目标】\n")[1])[0]
                writes.append([t["id"] for t in targets])
                return json.dumps(
                    dict(cases=[dict(case(t["id"]), generationTargetId=t["id"]) for t in targets])
                )
            inputs = json.JSONDecoder().raw_decode(prompt[prompt.index('{"material":') :])[0]
            self.assertIn(":case_review:", session_key)
            if len(inputs["cases"]) == 1:
                self.assertEqual(inputs["cases"][0]["case_title"], "P2")
                return '{"issues":[]}'
            issue = dict(
                kind="clarification",
                caseIds=[],
                testPointIds=["P1"],
                issue="是否允许",
                impact="无法判定",
                suggestion="确认规则",
                **{
                    k: []
                    for k in inputs["testPoints"][0]
                    if k.endswith("Ids") and k != "testPointIds"
                },
            )
            return json.dumps(dict(issues=[issue]))

        def factory(**_):
            bot = AsyncMock()
            bot.__aenter__.return_value = bot
            bot.run.side_effect = run
            return bot

        points = traceable_modules("登录", "登录")
        points["testPoints"][1]["name"] = "【登录】验证退出"

        async def execute():
            return await run_functional_detailed_case_batches(
                source_text=json.dumps(material()),
                requirement_analysis_json=json.dumps(analysis()),
                case_names_json=json.dumps(points),
                history_planning={"currentCases": []},
                session_key="narrow",
                skill_name=DETAILED_CASES_SKILL,
                from_config=factory,
            )

        with tempfile.TemporaryDirectory() as tmp:
            journal = BatchCheckpoint(Path(tmp), "narrow")
            token = context.set(ValidationContext(Path(tmp), lambda _: None, checkpoint=journal))
            try:
                with self.assertRaises(RecheckPoints):
                    await execute()
                stable_id = context.get().review_draft["cases"][1]["case_id"]
                journal.restart()
                output = json.loads(await execute())
            finally:
                context.reset(token)
        self.assertEqual(writes, [["P1", "P2"]])
        self.assertEqual(output["pendingTestPoints"][0]["pointId"], "P1")
        self.assertEqual([r["case_id"] for r in output["cases"]], [stable_id])

    async def test_resume_incomplete_draft_only_fills_failed_module(self):
        import tempfile
        from pathlib import Path

        from testing_agent_ai_worker.core.errors import AgentOutputError
        from testing_agent_ai_worker.tasks.functional_case_generate.batch_checkpoint import (
            BatchCheckpoint,
        )
        from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
            ValidationContext,
            context,
        )

        writes = []

        async def run(prompt, *, session_key):
            if ":module:" not in session_key:
                return '{"issues":[]}'
            (target,) = json.JSONDecoder().raw_decode(prompt.split("【本批生成目标】\n")[1])[0]
            writes.append(target["id"])
            if target["id"] == "P2" and writes.count("P2") == 1:
                raise AgentOutputError("timeout", reason="request_timeout")
            return json.dumps(
                {
                    "cases": [
                        dict(case(target["id"], target["module"]), generationTargetId=target["id"])
                    ]
                }
            )

        def factory(**_):
            bot = AsyncMock()
            bot.__aenter__.return_value = bot
            bot.run.side_effect = run
            return bot

        async def execute(draft=None):
            return await run_functional_detailed_case_batches(
                source_text=json.dumps(material()),
                requirement_analysis_json=json.dumps(analysis()),
                case_names_json=json.dumps(traceable_modules("甲", "乙")),
                history_planning={"currentCases": []},
                session_key="retry",
                skill_name=DETAILED_CASES_SKILL,
                from_config=factory,
                review_draft=draft,
            )

        with tempfile.TemporaryDirectory() as tmp:
            token = context.set(
                ValidationContext(
                    Path(tmp), lambda _: None, checkpoint=BatchCheckpoint(Path(tmp), "first")
                )
            )
            try:
                with self.assertRaises(AgentOutputError):
                    await execute()
                draft = context.get().review_draft
                self.assertTrue(draft["partial"])
                self.assertEqual(len(draft["cases"]), 1)
            finally:
                context.reset(token)
            token = context.set(
                ValidationContext(
                    Path(tmp), lambda _: None, checkpoint=BatchCheckpoint(Path(tmp), "resume")
                )
            )
            try:
                result = json.loads(await execute(draft))
            finally:
                context.reset(token)
        self.assertEqual([r["case_title"] for r in result["cases"]], ["P1", "P2"])
        self.assertEqual(result["cases"][0]["case_id"], draft["cases"][0]["case_id"])
        self.assertCountEqual(writes, ["P1", "P2", "P2"])
