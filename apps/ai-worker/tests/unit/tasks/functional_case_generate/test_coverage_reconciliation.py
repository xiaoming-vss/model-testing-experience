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

    def test_pending_text_does_not_override_confirmed_hover_or_frozen_criteria(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.pending_material import (
            attach_pending,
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
