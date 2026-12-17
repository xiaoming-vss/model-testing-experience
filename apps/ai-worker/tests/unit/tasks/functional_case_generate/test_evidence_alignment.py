"""Conflicting evidence must be resolved by the triggering event and its observation time."""

import json
import unittest
from copy import deepcopy
from unittest.mock import AsyncMock

from testing_agent_ai_worker.tasks.functional_case_generate.evidence_alignment import align_evidence
from testing_agent_ai_worker.tasks.functional_case_generate.validation import OutputValidationError


def path(key, event, point="p"):
    return dict(
        case_id=key,
        case_title=event,
        precondition=["任务执行中"],
        test_steps=[event, "查看任务阶段"],
        expected_results=["已触发", "留在原阶段"],
        sourcePoints=[dict(stage="case_names", pointId=point)],
    )


def verdict(*approved, **gaps):
    return json.dumps(dict(verified=approved, gaps=gaps))


def proposal(*refs):
    return json.dumps(dict(bindings=dict(G=list(refs)), gaps={}))


def link(key):
    return dict(caseId=key, step=2, assertion="留在原阶段")


class AlignmentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.row = dict(
            id="G",
            context="执行失败但尚未回传",
            action="查看阶段",
            expected="留在原阶段",
            pointIds=["p"],
            status="needs_review",
            evidence=[link("a"), link("b")],
        )
        self.data = dict(
            cases=[path("a", "暂不回传"), path("b", "心跳超时"), path("c", "执行失败", "other")],
            acceptanceEvidence=[self.row],
            reviewIssues=[dict(kind="unmet_target", caseIds=["b"], issue="把超时当成未回传")],
        )

    async def test_remove_wrong_link_only_after_independent_review(self):
        before = deepcopy(self.data["cases"])
        judge = AsyncMock(
            side_effect=[proposal(link("C1")), verdict("G"), verdict("G"), verdict("R0")]
        )
        await align_evidence(self.data, judge)
        self.assertEqual(self.data["cases"], before)
        self.assertEqual(self.row["status"], "mapped")
        self.assertEqual(
            self.row["evidence"],
            [dict(link("a"), assertionId="G.1", action="查看任务阶段", expected="留在原阶段")],
        )
        self.assertNotIn("reviewIssues", self.data)
        self.assertNotIn('"C3"', judge.await_args_list[0].args[0])

    async def test_veto_preserves_original_links_and_reason(self):
        judge = AsyncMock(side_effect=[proposal(link("C2")), verdict(G="超时不是失败回调")])
        await align_evidence(self.data, judge)
        self.assertEqual(self.row["status"], "needs_review")
        self.assertEqual([e["caseId"] for e in self.row["evidence"]], ["a", "b"])
        self.assertTrue(all(e["reviewReason"] == "超时不是失败回调" for e in self.row["evidence"]))
        self.assertEqual(len(self.data["reviewIssues"]), 1)

    async def test_invalid_candidate_identity_step_or_partition_cannot_publish(self):
        for invalid in [
            proposal(link("C3")),
            proposal(link("C9")),
            proposal(dict(link("C1"), step=3)),
            proposal(link("C1"), link("C1")),
            verdict("G"),
        ]:
            before = deepcopy(self.data)
            with self.assertRaises(OutputValidationError):
                await align_evidence(self.data, AsyncMock(return_value=invalid))
            self.assertEqual(before, self.data)

    async def test_keeps_independent_branches_and_other_review_items(self):
        self.row.update(
            context="任务失败或超时", status="mapped", evidence=[link("a")], pointIds=["p", "other"]
        )
        self.data["reviewIssues"] = [dict(kind="clarification", caseIds=["c"], issue="待确认")]
        judge = AsyncMock(
            side_effect=[proposal(link("C1"), link("C2")), verdict("G"), verdict("G")]
        )
        await align_evidence(self.data, judge)
        self.assertEqual([e["assertionId"] for e in self.row["evidence"]], ["G.1", "G.2"])
        self.assertEqual([e["caseId"] for e in self.row["evidence"]], ["a", "b"])
        self.assertEqual(self.data["reviewIssues"][0]["kind"], "clarification")

    async def test_review_of_all_affected_cases_required(self):
        self.data["reviewIssues"] = [
            dict(kind="readability", caseIds=["a", "b"], issue="未写明位置")
        ]
        judge = AsyncMock(
            side_effect=[
                proposal(link("C1")),
                verdict("G"),
                verdict("G"),
                verdict("R1", R0="a 仍缺少观察入口"),
            ]
        )
        await align_evidence(self.data, judge)
        self.assertEqual(self.row["status"], "needs_review")
        self.assertEqual(
            self.data["reviewIssues"],
            [dict(kind="readability", caseIds=["a"], issue="a 仍缺少观察入口")],
        )

    async def test_warning_from_other_case_does_not_block_resolved_evidence(self):
        self.data["reviewIssues"] = [dict(kind="readability", caseIds=["a", "b"], issue="缺入口")]
        judge = AsyncMock(
            side_effect=[
                proposal(link("C1")),
                verdict("G"),
                verdict("G"),
                verdict("R0", R1="b 缺入口"),
            ]
        )
        await align_evidence(self.data, judge)
        self.assertEqual(self.row["status"], "mapped")
        self.assertEqual(self.data["reviewIssues"][0]["caseIds"], ["b"])

    async def test_unsupported_result_is_not_cleared_by_step_selection(self):
        self.row["evidence"][0]["reviewReason"] = "没有材料依据"
        self.data["reviewIssues"] = [
            dict(kind="unsupported_expectation", caseIds=["a"], issue="无依据")
        ]
        judge = AsyncMock(side_effect=[proposal(link("C1")), verdict("G"), verdict("G")])
        await align_evidence(self.data, judge)
        self.assertEqual(self.row["status"], "needs_review")
        self.assertEqual(self.row["evidence"][0]["reviewReason"], "没有材料依据")

    async def test_missing_trigger_remains_visible_even_if_proposed_steps_are_valid(self):
        self.data["reviewIssues"] = []
        self.row.update(context="超时或执行失败后重试")
        judge = AsyncMock(
            side_effect=[proposal(link("C2")), verdict("G"), verdict(G="缺少执行失败后重试")]
        )
        await align_evidence(self.data, judge)
        self.assertEqual(self.row["status"], "needs_review")
        self.assertEqual(self.row["evidence"][0]["reviewReason"], "缺少执行失败后重试")
        self.assertEqual(self.row["evidence"][0]["caseId"], "b")

    async def test_no_new_review_for_settled_single_owner_or_non_step_criteria(self):
        self.row.update(status="mapped", evidence=[link("a")])
        self.data["acceptanceEvidence"].extend(
            [dict(status=s, evidence=[]) for s in ["historical", "excluded", "pending"]]
        )
        judge = AsyncMock()
        await align_evidence(self.data, judge)
        judge.assert_not_awaited()

    async def test_wrong_object_is_reselected_and_contradictory_count_cannot_pass(self):
        self.data["reviewIssues"] = []
        self.row.update(
            status="mapped",
            context="设备 A 已绑定",
            action="移入设备 A 所在行",
            expected="出现菜单",
            evidence=[link("a")],
        )
        self.data["cases"][0].update(
            test_steps=["查看设备 A", "查看设备 B"], expected_results=["出现菜单", "出现菜单"]
        )
        selection = dict(caseId="C1", step=1, assertion="出现菜单")
        judge = AsyncMock(side_effect=[proposal(selection), verdict("G"), verdict("G")])
        await align_evidence(self.data, judge)
        self.assertEqual(self.row["evidence"][0]["step"], 1)
        self.row.update(
            action="移除一台后查看按钮", expected="按钮括号中的数量更新为剩余实际选中的1台"
        )
        self.data["cases"][0]["expected_results"][0] = "绑定所选设备（0），成功 1 台"
        await align_evidence(self.data, AsyncMock(return_value=proposal(selection)))
        self.assertEqual(self.row["status"], "needs_review")
        self.assertIn("数量", self.row["evidence"][0]["reviewReason"])

    async def test_multi_point_history_needs_both_triggers_in_one_linked_body(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.historical_proof import (
            resolve_history_gaps,
        )

        self.data["reviewIssues"] = []
        self.row.update(
            pointIds=["p", "q"],
            action="提交“更换采集员”或“更换作业”后返回失败",
            expected="保留原关系",
        )
        self.data["historicalCaseFindings"] = [
            dict(
                caseId="old",
                decision="reuse",
                pointRefs=[dict(stage="case_names", pointId="q")],
                original=dict(
                    steps=[
                        dict(action=a, expected="保留原关系") for a in ["更换采集员", "更换作业"]
                    ]
                ),
            )
        ]
        proofs = [
            dict(caseId="H1", trigger=i, observation=i, triggerQuote=name, resultQuote="保留原关系")
            for i, name in enumerate(["更换采集员", "更换作业"], 1)
        ]
        for parts in [proofs[:1], proofs]:
            judge = AsyncMock(return_value=json.dumps(dict(proofs={"E1": parts}, gaps={})))
            await resolve_history_gaps(self.data, [], judge)
            if len(parts) == 1:
                self.assertEqual(self.row["status"], "needs_review")
                self.assertEqual(len(self.row["evidence"]), 2)
        self.assertEqual(self.row["status"], "historical")
        self.assertEqual(self.row["historicalCaseId"], "old")
        self.assertFalse(self.row["evidence"])
