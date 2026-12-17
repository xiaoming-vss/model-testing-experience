"""A single unstable response must not rewrite coverage or hide an explicit branch."""

import json
import unittest
from copy import deepcopy
from unittest.mock import AsyncMock

from testing_agent_ai_worker.tasks.functional_case_generate.audit_scope import scoped_checks
from testing_agent_ai_worker.tasks.functional_case_generate.target_audit import audit_targets
from testing_agent_ai_worker.tasks.functional_case_generate.validation import OutputValidationError


def answer(*ids, **gaps):
    return json.dumps({"verified": ids, "gaps": gaps})


def case(key):
    return dict(
        case_id=key,
        case_title="用例" + key,
        sourcePoints=[dict(stage="case_names", pointId=key)],
        precondition=[],
        test_steps=["1. 读取" + key],
        expected_results=["1. 未变更"],
    )


def point(key):
    return dict(id=key, name="在当前阶段尚未通过时，停留在当前阶段", materialBlockIds=[key])


def material():
    return dict(
        functions=[
            dict(
                sections=[
                    dict(
                        items=[
                            dict(
                                status="confirmed",
                                text="任一阶段未通过时不流转",
                                materialBlockIds=["p"],
                            ),
                            dict(status="confirmed", text="其他独立条件", materialBlockIds=["q"]),
                            dict(status="unconfirmed", text="待定消息", materialBlockIds=["p"]),
                        ]
                    )
                ]
            )
        ],
        materialBlocks=[
            dict(id="p", content={"items": ["准备阶段：满足前提", "提交阶段成功 = 审核完成"]})
        ],
    )


def proof(**overrides):
    return json.dumps(
        dict(
            proofs={
                "p": [
                    dict(
                        caseId="C2",
                        trigger=1,
                        observation=1,
                        triggerQuote="读取p",
                        resultQuote="未变更",
                    )
                    | overrides
                ]
            },
            gaps={},
        )
    )


def payload(prompt):
    return json.JSONDecoder().raw_decode(prompt[prompt.index('{"confirmed":') :])[0]


class StableAuditTests(unittest.IsolatedAsyncioTestCase):
    async def test_reverse_groups_complex_points_across_first_batches_without_simple_siblings(self):
        ids = [f"p{i}" for i in range(41)]
        points = [dict(point(k), name="重试中同时查看设备和按钮状态") for k in ids]
        rows = [
            dict(
                pointIds=["p40"],
                status="mapped",
                context="重试中",
                action="查看",
                expected=v,
                evidence=[dict(caseId="p40")],
            )
            for v in ("行状态", "按钮状态")
        ]
        data = dict(
            cases=[case(k) for k in ids] + [dict(case("p0"), case_id="another")],
            acceptanceEvidence=rows,
        )
        seen = []

        async def judge(text, offset):
            batch = payload(text)
            keys = list(batch["points"])
            seen.append(keys)
            if "challenge" in batch["points"].get("p0", {}):
                return json.dumps(dict(proofs={}, gaps={"p0": "行和按钮不在同一路径"}))
            if set(keys) == {"p0", "p40"}:
                self.assertEqual(len(batch["cases"]), 3)
                return answer("p40", p0="需在同一条路径检查")
            return answer(*keys)

        await audit_targets(data, points, judge)
        self.assertEqual(seen, [ids[:40], ids[40:], ["p40", "p0"], ["p0"]])
        self.assertEqual(data["reviewIssues"][0]["testPointIds"], ["p0"])
        self.assertTrue(all(row["status"] == "mapped" for row in rows))

    async def test_decider_only_sees_disputed_point_and_its_sources(self):
        points = [point("q"), dict(point("p"), name="核对状态")]
        data = dict(cases=[case("q"), case("p")], acceptanceEvidence=[])
        judge = AsyncMock(side_effect=[answer("q", p="可能缺失"), answer("p"), proof()])
        await audit_targets(data, points, judge, material())
        self.assertNotIn("reviewIssues", data)
        prompts = [call.args[0] for call in judge.await_args_list]
        a, b, c = map(payload, prompts)
        self.assertEqual(list(a["points"]), ["q", "p"])
        self.assertEqual(list(b["points"]), ["p"])
        self.assertNotIn("读取q", prompts[1])
        self.assertNotIn("其他独立条件", prompts[1])
        self.assertEqual(list(c["points"]), ["p"])
        self.assertEqual(len(c["cases"]), 1)
        self.assertEqual(c["points"]["p"]["challenge"], "可能缺失")
        self.assertNotIn("读取q", prompts[-1])
        self.assertNotIn("其他独立条件", prompts[-1])
        self.assertNotIn("待定消息", prompts[0])
        self.assertTrue(
            set(a["points"]["p"]["confirmed"]).isdisjoint(a["points"]["q"]["confirmed"])
        )

    async def test_decider_can_confirm_gap_and_does_not_leak_short_case_alias(self):
        data = dict(
            cases=[case("p")],
            acceptanceEvidence=[dict(pointIds=["p"], status="needs_review", evidence=[])],
        )
        judge = AsyncMock(
            side_effect=[
                answer("p"),
                answer(p="待查"),
                json.dumps(dict(proofs={}, gaps=dict(p="C1 未触发"))),
            ]
        )
        await audit_targets(data, [point("p")], judge)
        self.assertEqual(data["reviewIssues"][0]["issue"], "用例p 未触发")

    async def test_separate_required_stages_do_not_mark_passed_sibling(self):
        def row(context):
            return dict(
                context=context,
                action="查看状态",
                expected="不流转",
                pointIds=["p"],
                status="mapped",
                evidence=[dict(caseId="p")],
            )

        rows = [row("提交阶段"), row("准备阶段"), row("任务未通过")]
        data = dict(cases=[case("p")], acceptanceEvidence=rows)
        data["cases"][0]["test_steps"] = ["1. 查看准备与提交阶段"]
        reply = answer("p#2", **{"p#1": "未观察"})
        judge = AsyncMock(return_value=reply)
        await audit_targets(data, [point("p")], judge, material())
        self.assertEqual(judge.await_count, 2)
        self.assertEqual([r["status"] for r in rows], ["mapped", "needs_review", "needs_review"])
        self.assertEqual(data["reviewIssues"][0]["testPointIds"], ["p"])
        self.assertIn("准备阶段", data["reviewIssues"][0]["issue"])
        self.assertNotIn("#1", data["reviewIssues"][0]["issue"])

    async def test_no_partial_vote_when_output_invalid(self):
        data = dict(cases=[case("p")], acceptanceEvidence=[])
        data["cases"][0]["test_steps"] = ["1. 查看准备与提交阶段"]
        before = deepcopy(data)
        judge = AsyncMock(return_value=answer("p#1", "p#1"))
        with self.assertRaises(OutputValidationError):
            await audit_targets(data, [point("p")], judge, material())
        self.assertEqual(before, data)

    def test_no_expansion_for_unconfirmed_ambiguous_or_specific_stage(self):
        m = material()
        specific = dict(point("p"), name="提交阶段未通过时停留在当前阶段")
        self.assertEqual(list(scoped_checks({"p": specific}, m, [])[0]), ["p"])
        m["functions"][0]["sections"][0]["items"][0]["status"] = "unconfirmed"
        self.assertEqual(list(scoped_checks({"p": point("p")}, m, [])[0]), ["p"])
        m = material()
        m["materialBlocks"].append(
            dict(id="q", content=dict(items=["上报阶段：发送", "执行阶段：接收"]))
        )
        both = dict(point("p"), materialBlockIds=["p", "q"])
        self.assertEqual(list(scoped_checks({"p": both}, m, [])[0]), ["p"])

    def test_excludes_pending_cross_point_and_explicitly_excluded_criteria(self):
        base = dict(pointIds=["p"], context="初始", action="提交", expected="通过")
        checks, _ = scoped_checks(
            {"p": point("p")},
            {},
            [
                base,
                dict(base, status="pending"),
                dict(base, pointIds=["p", "q"]),
                dict(base, exclusionReason="排除"),
            ],
        )
        self.assertEqual(checks["p"]["criteria"], [["初始", "提交", "通过"]])

    async def test_dispute_rejects_unlinked_wrong_or_reversed_evidence(self):
        for changes in [
            dict(caseId="C1"),
            dict(observation=3),
            dict(trigger=2, observation=1),
            dict(resultQuote="不存在"),
            dict(triggerQuote="未变更"),
            dict(trigger=True),
        ]:
            data = dict(cases=[case("q"), case("p")], acceptanceEvidence=[])
            data["cases"][1]["test_steps"].append("2. 读取p")
            data["cases"][1]["expected_results"].append("2. 未变更")
            before = deepcopy(data)
            judge = AsyncMock(
                side_effect=[answer("q", p="未回读"), answer("p")] + [proof(**changes)] * 8
            )
            with self.subTest(changes=changes):
                await audit_targets(data, [point("q"), point("p")], judge)
                self.assertEqual([r["testPointIds"] for r in data.pop("reviewIssues")], [["p"]])
                self.assertEqual(before, data)

    async def test_ambiguous_gap_does_not_rewrite_unrelated_criteria(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.final_repairs import _affected

        issue = dict(kind="unmet_target", caseIds=["a"], testPointIds=["p"], issue="准备阶段缺口")
        row = dict(pointIds=["p"], evidence=[dict(caseId="a", reviewReason="其他问题")])
        self.assertFalse(_affected(row, issue))
        row["evidence"][0]["reviewReason"] = "初始问题；准备阶段缺口"
        self.assertTrue(_affected(row, issue))

    async def test_stage_identifiers_cannot_shadow_a_frozen_id(self):
        p = point("p")
        checks, _ = scoped_checks({"p": p, "p#1": point("p#1")}, material(), [])
        self.assertEqual(len(checks), 3)
        self.assertEqual(checks["p#1"]["point"], "p#1")
        self.assertEqual(checks["p#1#"]["stage"], "准备")

    async def test_missing_stages_never_go_to_model_and_keep_source_order(self):
        sample = dict(case("p"), precondition=["准备、提交阶段可用"])
        data = dict(cases=[sample], acceptanceEvidence=[])
        judge = AsyncMock()
        await audit_targets(data, [point("p")], judge, material())
        judge.assert_not_awaited()
        (issue,) = data["reviewIssues"]
        self.assertEqual(issue["testPointIds"], ["p"])
        self.assertLess(issue["issue"].index("准备阶段缺口"), issue["issue"].index("提交阶段缺口"))

    async def test_only_stage_with_body_evidence_can_receive_votes(self):
        sample = dict(case("p"), test_steps=["1. 读取提交阶段状态"])
        data = dict(cases=[sample], acceptanceEvidence=[])
        judge = AsyncMock(return_value=answer("p#2"))
        await audit_targets(data, [point("p")], judge, material())
        self.assertEqual(judge.await_count, 2)
        for call in judge.await_args_list:
            self.assertEqual(list(payload(call.args[0])["points"]), ["p#2"])
        (issue,) = data["reviewIssues"]
        self.assertIn("准备阶段缺口", issue["issue"])
        self.assertNotIn("提交阶段缺口", issue["issue"])

    async def test_verified_alternatives_go_directly_to_branch_proof(self):
        goal = dict(point("p"), name="桌面或移动端撤销后，订单仍未发布")
        data = dict(cases=[case("p")], acceptanceEvidence=[])
        judge = AsyncMock(
            side_effect=[
                answer("p"),
                json.dumps(dict(proofs={}, gaps={"p": "缺少移动端撤销"})),
            ]
        )
        await audit_targets(data, [goal], judge)
        self.assertEqual(judge.await_count, 2)
        self.assertIn("移动端", data["reviewIssues"][0]["issue"])
        self.assertIn("各自触发", payload(judge.await_args.args[0])["points"]["p"]["challenge"])

    async def test_branch_marker_in_module_alone_does_not_expand_target(self):
        goal = dict(point("p"), name="【导入或导出】读取当前文件名")
        data = dict(cases=[case("p")], acceptanceEvidence=[])
        judge = AsyncMock(return_value=answer("p"))
        await audit_targets(data, [goal], judge)
        judge.assert_awaited_once()
        self.assertNotIn("reviewIssues", data)
