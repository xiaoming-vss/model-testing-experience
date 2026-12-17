"""Exercise the boundaries where independent model work can safely be omitted."""

import asyncio
import json
import unittest
from unittest.mock import AsyncMock

from testing_agent_ai_worker.tasks.functional_case_generate.coverage_inputs import (
    library_findings,
    verify_matches,
)
from testing_agent_ai_worker.tasks.functional_case_generate.coverage_reconciliation import (
    repair_gaps,
)
from testing_agent_ai_worker.tasks.functional_case_generate.target_audit import audit_targets
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .test_coverage_reconciliation import fresh, stored


def payload(text, field):
    return json.JSONDecoder().raw_decode(text[text.index('{"' + field + '":') :])[0]


def history(size):
    ids = [f"P{i}" for i in range(size)]
    groups = [dict(pointIds=ids, module="账号", findingId="L2")]
    points = {
        k: dict(
            module="账号",
            title="提交",
            criteria=[dict(context="编辑", action="提交", expected="成功")],
        )
        for k in ids
    }
    findings = {f["id"]: f for f in library_findings([stored("a"), stored("b")])}
    return groups, points, findings


class ReviewEfficiencyTests(unittest.IsolatedAsyncioTestCase):
    async def match(self, size, rejected):
        calls = []

        async def review(text, phase):
            if "matches-" in phase:
                match = payload(text, "targets")
                self.assertTrue(all("criteria" not in row for row in match["targets"].values()))
                self.assertTrue(
                    all("caseSnapshotId" not in c and c["steps"] for c in match["cases"].values())
                )
                targets = match["targets"]
                calls.append(("match", list(targets)))
                return json.dumps(dict(verified=list(targets), gaps={}))
            targets = payload(text, "effectiveDecisions")["targets"]
            self.assertTrue(
                all(v["criterion"] == ["编辑", "提交", "成功"] for v in targets.values())
            )
            calls.append(("proof", list(targets)))
            proofs = {}
            gaps = {}
            for k, v in targets.items():
                if v["case"] == "L1" and k in rejected:
                    gaps[k] = "缺少关键证据"
                else:
                    proofs[k] = [
                        dict(
                            caseId=v["case"],
                            trigger=1,
                            observation=1,
                            triggerQuote="提交",
                            resultQuote="成功",
                        )
                    ]
            return json.dumps(dict(proofs=proofs, gaps=gaps))

        result = await verify_matches(*history(size), review)
        return result, calls

    async def test_joint_review_limits_readers_and_commits_only_after_all_return(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.joint_coverage import (
            reconcile_joint,
        )

        cases = [fresh(str(i), "p") for i in range(41)]
        for c in cases:
            c["test_steps"].append("2. 回读")
            c["expected_results"].append("2. 已保存")
        content = dict(cases=cases, historicalCaseFindings=[])
        active = peak = 0

        async def review(text, offset):
            nonlocal active, peak
            if '"candidates"' not in text:
                return json.dumps(dict(verified=["N1"], gaps={}))
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0)
            active -= 1
            ids = payload(text, "candidates")["candidates"]
            if "N1" in ids:
                return json.dumps(
                    dict(
                        groups=dict(
                            N1=[
                                dict(caseId="L1", branch="首次", steps=[1], sourceSteps=[1]),
                                dict(caseId="L2", branch="再次", steps=[1], sourceSteps=[2]),
                            ]
                        )
                    )
                )
            self.assertEqual(len(content["cases"]), 41)
            return '{"groups":{}}'

        await reconcile_joint(content, [stored("a"), stored("b")], review)
        self.assertEqual(peak, 2)
        self.assertEqual(len(cases), 40)
        self.assertEqual([f["caseId"] for f in content["historicalCaseFindings"]], ["a", "b"])

    async def test_primary_complete_skips_unused_alternatives(self):
        groups, calls = await self.match(12, set())
        self.assertEqual(len(calls), 2)
        self.assertEqual(groups[0]["findingId"], "L1")
        self.assertEqual(len(groups[0]["pointIds"]), 12)

    async def test_only_missing_proof_goes_to_next_rank(self):
        groups, calls = await self.match(12, {"E1"})
        self.assertEqual(calls[2], ("match", ["P0#1"]))
        self.assertEqual({g["findingId"]: len(g["pointIds"]) for g in groups}, {"L1": 11, "L2": 1})

    async def test_small_batch_does_not_create_extra_rounds(self):
        groups, calls = await self.match(2, set())
        self.assertEqual(len(calls), 2)
        self.assertEqual(groups[0]["findingId"], "L1")

    async def test_rejected_primary_does_not_suppress_lower_rank_when_all_fail(self):
        requests = []

        async def reject(text, phase):
            ids = list(payload(text, "targets")["targets"])
            requests.extend(ids)
            return json.dumps(dict(verified=[], gaps={k: "不适用" for k in ids}))

        groups = await verify_matches(*history(25), reject)
        self.assertEqual(len(requests), 50)
        self.assertEqual(len(set(requests)), 50)
        self.assertIsNone(groups[0]["findingId"])
        self.assertEqual(len(groups[0]["pointIds"]), 25)

    async def test_only_pending_point_checked_early_and_final_still_checks_all(self):
        points = [dict(id=k, name="提交", materialBlockIds=["b"]) for k in ["p", "q"]]
        cases = [fresh("first", "p"), fresh("second", "q")]
        issue = dict(kind="unmet_target", caseIds=["second"], testPointIds=[])
        content = dict(cases=cases, historicalCaseFindings=[], reviewIssues=[issue])
        seen = []

        async def review(text, offset):
            ids = list(payload(text, "confirmed")["points"])
            seen.append(ids)
            return json.dumps(dict(verified=ids, gaps={}))

        await repair_gaps(content, [], [], {}, points, review, final_audit=True)
        self.assertEqual(seen, [["q"]])
        content["acceptanceEvidence"] = []
        await audit_targets(content, points, review)
        self.assertEqual(seen[1:], [["p", "q"]])

    async def test_no_precheck_calls_but_missing_source_still_blocks(self):
        judge = AsyncMock()
        points = [dict(id="p", name="提交", materialBlockIds=["b"])]
        content = dict(cases=[fresh("c", "p")], historicalCaseFindings=[])
        await repair_gaps(content, [], [], {}, points, judge, final_audit=True)
        with self.assertRaisesRegex(ModelContractError, "遗漏"):
            await repair_gaps(content, [], [], {}, points + [dict(id="q")], judge, final_audit=True)
        judge.assert_not_awaited()

    async def test_legacy_without_final_audit_still_checks_every_point(self):
        judge = AsyncMock(return_value=json.dumps(dict(verified=["p"], gaps={})))
        content = dict(cases=[fresh("c", "p")], historicalCaseFindings=[])
        await repair_gaps(
            content, [], [], {}, [dict(id="p", name="提交", materialBlockIds=["b"])], judge
        )
        judge.assert_awaited_once()


class JointStepTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.step_evidence import (
            build_evidence,
        )

        from .test_step_evidence import criterion

        self.case = fresh("a", "P1")
        self.case.update(
            criterionSteps={"G1": 1},
            test_steps=["1. 提交", "2. 回读"],
            expected_results=["1. 成功", "2. 一致"],
        )
        self.rows = build_evidence([criterion("G1", "提交", "成功并回读一致")], [self.case], [], [])
        self.content = dict(cases=[self.case], acceptanceEvidence=self.rows)
        self.audit = dict(sources={"C1.1": ["b"], "C1.2": ["b"]}, changes={})
        self.verdict = dict(
            unchanged=[],
            revised={"L1": [dict(step=1, assertion="成功"), dict(step=2, assertion="一致")]},
            unresolved={},
        )

    async def run_check(self, judge):
        from testing_agent_ai_worker.tasks.functional_case_generate.expectation_basis import (
            check_expectations,
        )

        await check_expectations(
            self.content,
            dict(materialBlocks=[dict(id="b", content={"text": "提交成功"})]),
            {},
            judge,
        )

    async def test_link_and_every_step_verified_once(self):
        judge = AsyncMock(return_value=json.dumps(dict(self.audit, assertions=self.verdict)))
        await self.run_check(judge)
        self.assertEqual(judge.await_count, 1)
        data = payload(judge.await_args.args[0], "blocks")
        self.assertEqual(data["links"]["L1"]["caseId"], "C1")
        self.assertEqual(data["requiredStepKeys"], ["C1.1", "C1.2"])
        self.assertEqual([e["assertionId"] for e in self.rows[0]["evidence"]], ["G1.1", "G1.2"])
        self.assertEqual(self.rows[0]["evidence"][1]["action"], "2. 回读")

    async def test_missing_sources_or_assertions_cannot_publish(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
            OutputValidationError,
        )

        for bad in [
            self.audit,
            dict(self.audit, sources={"C1.1": ["b"]}, assertions=self.verdict),
            dict(self.audit, assertions=dict(self.verdict, revised={})),
            dict(
                self.audit,
                assertions=dict(self.verdict, revised={"L1": [dict(step=3, assertion="越界")]}),
            ),
        ]:
            before = json.dumps(self.content)
            with self.assertRaises(OutputValidationError):
                await self.run_check(AsyncMock(return_value=json.dumps(bad)))
            self.assertEqual(json.dumps(self.content), before)

    async def test_combined_truncation_falls_back_to_separate_checks(self):
        from types import SimpleNamespace

        judge = AsyncMock(
            side_effect=[
                SimpleNamespace(content="broken", finish_reason="length"),
                json.dumps(self.verdict),
                json.dumps(self.audit),
            ]
        )
        import asyncio
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from threading import BoundedSemaphore

        from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
            ValidationContext,
            context,
        )

        with TemporaryDirectory() as temp:
            token = context.set(
                ValidationContext(Path(temp), lambda _: None, review_limiter=BoundedSemaphore(1))
            )
            try:
                await asyncio.wait_for(self.run_check(judge), 2)
            finally:
                context.reset(token)
        self.assertEqual(judge.await_count, 3)
        self.assertEqual(len(self.rows[0]["evidence"]), 2)

    async def test_change_requires_separate_verification_and_updates_actual_evidence(self):
        audit = dict(
            self.audit,
            assertions=self.verdict,
            changes={"C1.2": dict(reason="补充对象", action="回读记录", expected=None)},
        )
        decision = dict(verdict="apply", quote="提交成功", reason="已核实", additionalQuotes={})
        judge = AsyncMock(
            side_effect=[json.dumps(audit), json.dumps(dict(decisions={"C1.2": decision}))]
        )
        await self.run_check(judge)
        self.assertEqual(judge.await_count, 2)
        self.assertEqual(self.rows[0]["evidence"][1]["action"], "2. 回读记录")
        self.assertIn('"C1.2": ["一致"]', judge.await_args.args[0])

    async def test_overflow_does_not_resend_requirement_or_publish_on_failure(self):
        from copy import deepcopy

        self.content["cases"] = [dict(self.case, case_id=str(i)) for i in range(2)]
        self.content["acceptanceEvidence"] = [
            dict(
                self.rows[0],
                id=f"G{i}",
                evidence=[dict(self.rows[0]["evidence"][0], caseId=str(i % 2))],
            )
            for i in range(34)
        ]
        original = deepcopy(self.content)
        overflow = json.dumps(dict(unchanged=["L1", "L2"], revised={}, unresolved={}))
        with self.assertRaises(TimeoutError):
            await self.run_check(AsyncMock(side_effect=[overflow, TimeoutError()]))
        self.assertEqual(self.content, original)
        combined = dict(
            sources={f"C{i}.{n}": ["b"] for i in (1, 2) for n in (1, 2)},
            changes={},
            assertions=dict(unchanged=[f"L{i}" for i in range(1, 33)], revised={}, unresolved={}),
        )
        judge = AsyncMock(side_effect=[overflow, json.dumps(combined)])
        await self.run_check(judge)
        self.assertEqual(judge.await_count, 2)
        self.assertNotIn('"blocks":', judge.await_args_list[0].args[0])
        self.assertTrue(
            all("assertionId" in row["evidence"][0] for row in self.content["acceptanceEvidence"])
        )

    async def test_unresolved_link_keeps_its_reason(self):
        verdict = dict(unchanged=[], revised={}, unresolved={"L1": "未回读"})
        await self.run_check(
            AsyncMock(return_value=json.dumps(dict(self.audit, assertions=verdict)))
        )
        self.assertEqual(self.rows[0]["status"], "needs_review")
        self.assertEqual(self.rows[0]["evidence"][0]["reviewReason"], "未回读")

    def test_possible_merges_and_dense_paths_keep_independent_checks(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.execution_groups import (
            before_merge,
        )

        self.assertEqual(before_merge(self.content), [])
        self.case["precondition"] = ["1. 已登录"]
        self.content["cases"].append(dict(self.case, case_id="b"))
        self.assertEqual(before_merge(self.content), self.rows)
        self.content["cases"].pop()
        self.assertEqual(
            len(before_merge(dict(self.content, acceptanceEvidence=self.rows * 33))), 33
        )


class ConsolidationTests(unittest.IsolatedAsyncioTestCase):
    async def test_equal_bodies_share_verdict_but_keep_direction_and_identities(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.coverage_reconciliation import (
            _approved,
        )

        pool = {f"N{i}": dict(fresh(str(i), str(i)), case_title="同一用例") for i in range(1, 13)}
        pool["H1"] = dict(original=stored("old"))
        pairs = [(f"N{i}", "H1") for i in range(1, 13)]
        ok = dict(approve=True, steps=[1], reason="已核对")
        judge = AsyncMock(return_value=json.dumps(dict(decisions={"D1": ok})))
        self.assertEqual(await _approved(pairs, pool, judge), [(*pair, [1]) for pair in pairs])
        self.assertEqual(judge.await_count, 1)
        pool["N2"]["expected_results"] = ["1. 另一个预期"]
        self.assertEqual(await _approved(pairs[:2], pool, judge), [("N1", "H1", [1])])
        self.assertIn('"D2"', judge.await_args.args[0])

    def test_gap_reasons_are_preserved_without_grouping_other_points(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.coverage_reconciliation import (
            _merge_gaps,
        )

        original = dict(blockId="b", pointId="p", target="提交", reason="超时")
        gaps = [original, dict(original, reason="失败"), original, dict(original, pointId="q")]
        self.assertEqual(_merge_gaps(gaps), [original, gaps[1], gaps[-1]])

    async def test_single_module_with_two_batches_skips_global_pass(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.case_review import review_cases

        from .fixtures import analysis, material

        bot = AsyncMock()
        bot.__aenter__.return_value = bot
        bot.run.return_value = '{"issues":[]}'
        cases = [dict(fresh(k, k), generationTargetId=k) for k in ["p", "q"]]
        batches = [
            dict(
                targets=[
                    dict(
                        id=c["case_id"],
                        module="登录",
                        pointRefs=c["sourcePoints"],
                        title=c["case_title"],
                    )
                ],
                payload=dict(testPoints=[]),
            )
            for c in cases
        ]
        result, issues = await review_cases(
            cases=cases,
            batches=batches,
            material=material(),
            scope=analysis(),
            factory=lambda **_: bot,
            config_path=None,
            directory=None,
            session_key="one",
            skill_name="cases",
            progress=AsyncMock(),
            media=None,
        )
        self.assertEqual(result, cases)
        self.assertFalse(issues)
        self.assertEqual(bot.run.await_count, 2)
