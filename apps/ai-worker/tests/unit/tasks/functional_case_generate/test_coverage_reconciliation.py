"""Coverage across supplemental, historical and current requirement cases."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from testing_agent_ai_worker.tasks.functional_case_generate.case_planning import _materialize_plan
from testing_agent_ai_worker.tasks.functional_case_generate.coverage_inputs import (
    library_findings,
    reconcile_retirements,
    review_retention,
    split_supplements,
    verify_matches,
)
from testing_agent_ai_worker.tasks.functional_case_generate.coverage_reconciliation import (
    reconcile,
    repair_gaps,
    transfer_cases,
)
from testing_agent_ai_worker.tasks.functional_case_generate.step_evidence import build_evidence


def agent(*results):
    return AsyncMock(
        side_effect=[SimpleNamespace(content=json.dumps(r, ensure_ascii=False)) for r in results]
    )


def fresh(key, point):
    return dict(
        case_id=key,
        case_title=key,
        case_module="登录",
        case_type="功能测试",
        priority="2",
        precondition=[],
        test_steps=["1. 提交"],
        expected_results=["1. 成功"],
        sourcePoints=[dict(stage="case_names", pointId=point)],
        criterionSteps={point: 1},
    )


def stored(key):
    return dict(
        caseId=key,
        caseSnapshotId="s",
        requirementId="r",
        title=key,
        module="登录",
        preconditions=[],
        steps=[dict(position=1, action="提交", expected="成功")],
    )


class ReconciliationTests(unittest.IsolatedAsyncioTestCase):
    async def test_split_preserves_batch_and_routes_only_remaining_assertions(self):
        f = [dict(module="登录", title="成功", ref=dict(pointId="p", stage="case_names"))]
        s = [
            dict(
                title="成功与拒绝",
                module=None,
                impact={},
                ref=dict(stage="historical_test_case_verification", pointId="a", batchId="b"),
            )
        ]
        judge = agent(
            {
                "parts": {
                    "S1": [
                        {"assertion": "提交成功", "pointId": "p"},
                        {"assertion": "被拒绝", "pointId": None},
                    ]
                }
            }
        )
        residual = await split_supplements(f, s, judge)
        self.assertEqual([r["title"] for r in residual], ["被拒绝"])
        self.assertEqual(f[0]["also"][0]["batchId"], "b")
        rows = library_findings([stored("used"), stored("unused")])
        plan = _materialize_plan(
            [
                dict(pointIds=["P1"], module="登录", findingId="L1"),
                dict(pointIds=["P2"], module="登录", findingId=None),
            ],
            {"P1": f[0], "P2": residual[0]},
            {r["id"]: r for r in rows},
        )
        self.assertEqual([c["caseId"] for c in plan.findings], ["used"])
        self.assertEqual(plan.findings[0]["pointRefs"][1]["assertion"], "提交成功")
        self.assertEqual(plan.targets[0]["pointRefs"][0]["assertion"], "被拒绝")

    async def test_incomplete_match_goes_back_to_generation(self):
        groups = [dict(pointIds=["P1", "P2"], module="登录", findingId="L1")]
        points = {
            k: dict(module="登录", title=k, ref={"stage": "case_names", "pointId": k})
            for k in groups[0]["pointIds"]
        }
        findings = {"L1": library_findings([stored("used")])[0]}
        checked = await verify_matches(
            groups, points, findings, agent(dict(verified=["P1"], gaps={"P2": "缺少失败预期"}))
        )
        plan = _materialize_plan(checked, points, findings)
        self.assertEqual(plan.targets[0]["id"], "P2")
        self.assertEqual(len(plan.findings[0]["pointRefs"]), 1)

    async def test_lost_business_target_cannot_offset_coverage(self):
        items = [
            dict(id="F1", decision="invalidate", caseId="old", original=stored("old")),
            dict(
                id="F2",
                decision="modify",
                caseId="new",
                original=stored("new"),
                draft=stored("new"),
            ),
        ]
        await review_retention(
            items,
            {"a": "旧入口取消"},
            agent({"decisions": {"F1": {"hold": False, "reason": "入口取消", "evidence": ["a"]}}}),
        )
        await reconcile_retirements(
            items, agent(dict(verified=[], gaps={"R1": "A1 同一数据保留关联目标"}))
        )
        self.assertEqual(items[0]["decision"], "needs_confirmation")
        self.assertEqual(items[0]["retentionReview"]["relatedCaseId"], "new")
        self.assertTrue(items[0]["retentionReview"]["hold"])

    async def test_verified_duplicate_transfers_evidence_with_original_numbering(self):
        cases = [fresh("a", "g1"), fresh("b", "g2")]
        issues = [dict(kind="duplicate_candidate", caseIds=["a", "b"])]
        judge = agent(
            dict(gaps=[], overlaps=[dict(drop="N2", keep="N1")]),
            dict(decisions={"D1": dict(approve=True, steps=[1], reason="同一步骤")}),
        )
        await reconcile(cases, [], issues, [], {}, [], judge)
        self.assertEqual([r["case_id"] for r in cases], ["a"])
        self.assertEqual(issues, [])
        evidence = build_evidence([dict(id=k, pointIds=[k]) for k in ["g1", "g2"]], cases, [], [])
        self.assertEqual([r["evidence"][0]["caseId"] for r in evidence], ["a", "a"])

    async def test_library_reference_is_not_duplicated_or_chained(self):
        a, b = fresh("a", "p1"), fresh("b", "p2")
        cases = [a, b]
        keep = dict(caseId="old", pointRefs=[], decision="reuse")
        findings = []
        transfer_cases(
            cases,
            findings,
            [],
            {"N1": a, "N2": b, "L1": keep},
            [("N1", "N2", [1]), ("N2", "L1", [1])],
        )
        self.assertEqual([c["case_id"] for c in cases], ["b"])
        self.assertFalse(findings)
        self.assertEqual(len(b["sourcePoints"]), 2)

    async def test_repair_uses_only_verified_steps_and_existing_evidence(self):
        base = dict(cases=[fresh("a", "p1")], historicalCaseFindings=[])
        gap = {"target": "提交", "pointId": None, "blockId": "b", "reason": "补充目标"}
        new = {
            k: v
            for k, v in fresh("新增", "g").items()
            if k not in ("case_id", "sourcePoints", "criterionSteps")
        }
        judge = agent(
            dict(
                options={
                    "G1": dict(complete=["L1"], extend=[]),
                    "G2": dict(complete=[], extend=[]),
                    "G3": dict(complete=[], extend=[]),
                }
            ),
            dict(checks={"G2": {"N1": None}, "G3": {"N1": None}}),
            dict(
                repairs={
                    "G1": dict(existing="L1", case=None, reason="已有"),
                    "G2": dict(existing=None, case=new, reason="补充", quote="提交成功"),
                    "G3": dict(existing=None, case=None, reason="材料不明确"),
                }
            ),
            dict(verified=["G1", "G2"], gaps={}),
        )
        await repair_gaps(
            base,
            [gap, dict(gap, target="另一个提交入口"), dict(gap, target="提交后回读")],
            [stored("old")],
            {"materialBlocks": [dict(id="b", content={"text": "提交成功"})]},
            [dict(id="p1", name="提交", materialBlockIds=["b"])],
            self.with_audit(judge),
        )
        self.assertEqual(
            [r["status"] for r in base["coverageChecks"]], ["matched", "added", "needs_review"]
        )
        self.assertEqual(base["historicalCaseFindings"][0]["caseId"], "old")
        self.assertEqual(base["cases"][1]["sourcePoints"][0]["pointId"], "b")
        self.assertEqual(base["coverageChecks"][1]["caseId"], base["cases"][1]["case_id"])

    def with_audit(self, judge):
        async def review(prompt, index):
            if "逐点核对最终执行路径" in prompt:
                return SimpleNamespace(content=json.dumps(dict(verified=["p1"], gaps={})))
            return await judge(prompt, index)

        return review

    async def test_shared_execution_advice_keeps_both_formal_identities(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.coverage_inputs import (
            finish_history_review,
        )

        data = {"historicalCaseFindings": library_findings([stored("a"), stored("b")])}
        await finish_history_review(
            data, agent(dict(groups=[dict(members=["C1", "C2"], common="登录", keep="权限差异")]))
        )
        self.assertEqual(data["sharedChecks"][0]["caseIds"], ["a", "b"])
        self.assertEqual(len(data["historicalCaseFindings"]), 2)

    async def test_partial_duplicate_veto_preserves_both_paths(self):
        cases = [fresh("a", "p1"), fresh("b", "p2")]
        judge = agent(
            dict(gaps=[], overlaps=[dict(drop="N1", keep="N2")]),
            dict(decisions={"D1": dict(approve=False, steps=[], reason="观察入口不同")}),
        )
        await reconcile(cases, [], [], [], {}, [], judge)
        self.assertEqual([c["case_id"] for c in cases], ["a", "b"])

    async def test_inadequate_correction_is_reported_not_counted(self):
        base = dict(cases=[fresh("a", "p1")], historicalCaseFindings=[])
        gap = {"target": "提交", "pointId": None, "blockId": "b", "reason": "补充目标"}
        judge = agent(
            dict(options={"G1": dict(complete=["L1"], extend=[])}),
            dict(repairs={"G1": dict(existing="L1", case=None, reason="匹配")}),
            dict(verified=[], gaps={"G1": "没有验证失败路径"}),
        )
        await repair_gaps(
            base,
            [gap],
            [stored("old")],
            {"materialBlocks": [dict(id="b", content={})]},
            [dict(id="p1", name="提交", materialBlockIds=["b"])],
            self.with_audit(judge),
        )
        self.assertEqual(base["coverageChecks"][0]["status"], "needs_review")
        self.assertEqual(base["historicalCaseFindings"], [])

    async def test_missing_source_guard_can_be_checked_without_inventing_a_button(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.coverage_reconciliation import (
            recover_material_gaps,
        )

        base = dict(
            cases=[],
            coverageChecks=[
                dict(
                    status="needs_review",
                    blockId="b",
                    pointId=None,
                    target="未通过禁止下发",
                    resolution="不得假设拒绝按钮",
                )
            ],
        )
        case = dict(
            case_module="审核",
            case_title="未通过禁止下发",
            case_type="功能测试",
            priority="1",
            precondition=["1. 审核未通过"],
            test_steps=["1. 尝试下发并回查记录"],
            expected_results=["1. 未下发"],
        )
        judge = agent(
            dict(repairs={"B1": dict(existing=None, case=case, reason="从既有初态发起")}),
            dict(verified=["B1"], gaps={}),
        )
        await recover_material_gaps(base, {"materialBlocks": [dict(id="b", content={})]}, judge)
        self.assertEqual(base["coverageChecks"][0]["status"], "added")
        self.assertEqual(base["coverageChecks"][0]["caseId"], base["cases"][0]["case_id"])
        self.assertEqual(base["cases"][0]["sourcePoints"][0]["pointId"], "b")

    async def test_defer_shared_target_until_evidence_is_bound(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.coverage_reconciliation import (
            finish_transfers,
        )

        a, b = fresh("a", "p"), fresh("b", "p")
        cases = [a, b]
        keep = dict(caseId="existing", pointRefs=[], decision="reuse")
        findings = []
        pending = []
        transfer_cases(
            cases, findings, [], {"N1": a, "N2": b, "L1": keep}, [("N1", "L1", [1])], pending
        )
        self.assertEqual(len(cases), 2)
        self.assertEqual(len(pending), 1)
        row = dict(id="G1", evidence=[dict(caseId="a", step=1)], status="mapped")
        content = dict(cases=cases, historicalCaseFindings=findings, acceptanceEvidence=[row])
        finish_transfers(content, pending)
        self.assertEqual(content["cases"], [b])
        self.assertEqual(row["historicalCaseId"], "existing")
        self.assertEqual(row["status"], "historical")
        self.assertEqual(keep["matchedChecks"][0]["criteria"], ["G1"])

    async def test_vetoed_legacy_action_does_not_get_credit(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.coverage_reconciliation import (
            recover_material_gaps,
        )

        ref = dict(stage="material", pointId="b", assertion="禁止下发")
        data = dict(
            cases=[],
            historicalCaseFindings=[
                dict(
                    origin="current",
                    decision="reuse",
                    caseId="old",
                    original=stored("old"),
                    pointRefs=[ref],
                )
            ],
            coverageChecks=[dict(caseId="old", status="matched", target="禁止下发", blockId="b")],
        )
        judge = agent(
            dict(verified=[], gaps={"B1": "假设存在否决按钮"}),
            dict(repairs={"B1": dict(existing=None, case=None, reason="无法确认")}),
        )
        await recover_material_gaps(data, {"materialBlocks": [dict(id="b", content={})]}, judge)
        self.assertEqual(data["coverageChecks"][0]["status"], "needs_review")
        self.assertFalse(data["historicalCaseFindings"])


class JointReviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_gap_can_use_two_verified_branches_without_creating_a_case(self):
        gap = dict(blockId="b", pointId=None, target="非失败时禁止重试", reason="两个状态")
        base = dict(cases=[fresh("a", "x")], historicalCaseFindings=[])
        branches = [
            dict(caseId="L1", steps=[1], branch="等待"),
            dict(caseId="L2", steps=[1], branch="执行中"),
        ]
        judge = agent(
            dict(options={"G1": dict(complete=[], extend=[], joint=branches)}),
            dict(repairs={"G1": dict(existing=branches, case=None, reason="两个独立初态")}),
            dict(verified=["G1"], gaps={}),
        )
        await repair_gaps(
            base,
            [gap],
            [stored("a1"), stored("a2")],
            dict(materialBlocks=[dict(id="b", content={})]),
            [],
            judge,
        )
        self.assertEqual(len(base["cases"]), 1)
        self.assertEqual([m["caseId"] for m in base["jointChecks"][0]["members"]], ["a1", "a2"])
        for finding in base["historicalCaseFindings"]:
            self.assertEqual(finding["pointRefs"], base["jointChecks"][0]["sources"])

    async def test_veto_keeps_original_and_only_transfers_single_owner_evidence(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.joint_coverage import (
            reconcile_joint,
        )

        case = fresh("new", "p")
        case["test_steps"].append("2. 再次提交")
        case["expected_results"].append("2. 被拒绝")
        row = dict(status="mapped", evidence=[dict(caseId="new", step=2)])
        data = dict(cases=[case], historicalCaseFindings=[], acceptanceEvidence=[row])
        proposal = dict(
            groups=dict(
                N1=[
                    dict(caseId="L1", branch="首次", steps=[1], sourceSteps=[1]),
                    dict(caseId="L2", branch="再次", steps=[1], sourceSteps=[2]),
                ]
            )
        )
        library = [stored("a"), stored("b")]
        await reconcile_joint(
            data, library, agent(proposal, dict(verified=[], gaps={"N1": "同一记录的连续操作"}))
        )
        self.assertEqual(data["cases"], [case])
        self.assertFalse(data["historicalCaseFindings"])
        row["evidence"].append(dict(caseId="new", step=1))
        await reconcile_joint(data, library, agent(proposal, dict(verified=["N1"], gaps={})))
        self.assertEqual(data["cases"], [case])
        row["evidence"].pop()
        await reconcile_joint(data, library, agent(proposal, dict(verified=["N1"], gaps={})))
        self.assertFalse(data["cases"])
        self.assertEqual(row, dict(status="historical", historicalCaseId="b", evidence=[]))

    async def test_target_audit_uses_new_and_reused_bodies_and_excludes_retired(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.target_audit import (
            audit_targets,
        )

        case = fresh("new", "p")
        old = stored("old")
        old["steps"][0]["expected"] = "成功后不可重试"
        findings = [
            dict(caseId="old", decision="reuse", original=old, pointRefs=case["sourcePoints"]),
            dict(
                caseId="other",
                decision="invalidate",
                original=stored("other"),
                pointRefs=case["sourcePoints"],
            ),
        ]
        data = dict(cases=[case], historicalCaseFindings=findings)
        judge = agent(dict(verified=["p"], gaps={}), dict(verified=["p"], gaps={}))
        await audit_targets(data, [dict(id="p", name="重试", materialBlockIds=[])], judge)
        prompt = judge.await_args.args[0]
        self.assertIn("成功后不可重试", prompt)
        self.assertIn("C2", prompt)
        self.assertNotIn("C3", prompt)

    def test_pending_text_does_not_override_confirmed_hover_or_frozen_criteria(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.pending_material import (
            attach_pending,
            confirmed_gaps,
            generation_material,
            project_points,
        )

        items = [
            dict(text="展示说明", status="confirmed", materialBlockIds=["b"]),
            dict(text="具体措辞", status="unconfirmed", materialBlockIds=["u"]),
        ]
        material = dict(
            functions=[dict(sections=[dict(items=items)])],
            materialBlocks=[dict(id="u", content=dict(text="具体措辞"))],
        )
        point = dict(id="p", module="提示", name="显示具体措辞", materialBlockIds=["b", "u"])
        exact = dict(id="g", pointIds=["p"], materialBlockIds=["u"], expected="具体措辞")
        behavior = dict(
            id="h", pointIds=["p"], materialBlockIds=["b"], action="悬停", expected="展示说明"
        )
        frozen = dict(testPoints=[point], acceptanceCriteria=[exact, behavior])
        self.assertEqual(
            confirmed_gaps([dict(blockId="u"), dict(blockId="b")], material), [dict(blockId="b")]
        )
        result = project_points(frozen, material)
        self.assertNotIn("具体措辞", json.dumps(generation_material(material), ensure_ascii=False))
        self.assertEqual(result["testPoints"][0]["name"], "【提示】验证悬停，展示说明")
        self.assertEqual(result["acceptanceCriteria"][0]["pointIds"], [])
        self.assertEqual(exact["pointIds"], ["p"])
        data = dict(
            acceptanceEvidence=[
                dict(result["acceptanceCriteria"][0], status="excluded", evidence=[])
            ]
        )
        attach_pending(data, material, frozen)
        self.assertEqual(data["acceptanceEvidence"][0], dict(exact, status="pending", evidence=[]))
        self.assertEqual(data["pendingConfirmations"], [dict(blockId="u", items=["具体措辞"])])
        point["confirmedCriteria"] = dict(expectedResult="具体措辞")
        self.assertEqual(project_points(frozen, material), frozen)
        del point["confirmedCriteria"]
        items[0]["materialBlockIds"].append("u")
        self.assertEqual(project_points(frozen, material), frozen)
