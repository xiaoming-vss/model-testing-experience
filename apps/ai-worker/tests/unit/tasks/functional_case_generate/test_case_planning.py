import json
import unittest
from unittest.mock import AsyncMock, patch

from testing_agent_ai_worker.tasks.functional_case_generate.case_planning import (
    _materialize_plan,
    plan_case_generation,
    planning_points,
)
from testing_agent_ai_worker.tasks.functional_case_generate.detailed_batches import (
    _build_model_batches,
    run_functional_detailed_case_batches,
)

from .fixtures import traceable_modules


def point(point_id, module, *, history=False):
    ref = {"stage": "historical_test_case_verification" if history else "case_names"}
    result = {"title": "验证导出", "module": module, "ref": {**ref, "pointId": point_id}}
    if history:
        result["impact"] = {"currentRule": "允许导出"}
    return result


def group(point_ids, module, finding=None):
    return {"pointIds": point_ids, "module": module, "findingId": finding, "reason": "验证依据"}


def finding(case_id, decision):
    return {"caseId": case_id, "decision": decision, "case": {"title": "旧用例"}}


class CasePlanningTests(unittest.IsolatedAsyncioTestCase):
    async def test_current_cases_without_history_verification_are_checked_before_reuse(self):
        saved = {
            "caseId": "C1",
            "caseSnapshotId": "S1",
            "title": "验证注销",
            "steps": [{"action": "点击注销", "expected": "返回登录页"}],
        }
        bot = AsyncMock()
        bot.__aenter__.return_value = bot
        bot.run.side_effect = [
            json.dumps({"groups": [group(["P1"], "账号", "L1")]}),
            json.dumps({"verified": [], "gaps": {"P1": "没有验证登录"}}),
        ]
        plan = await plan_case_generation(
            functional=planning_points(traceable_modules("账号")),
            material="{}",
            history={"currentCases": [saved]},
            factory=lambda **_: bot,
            config_path=None,
            workspace=None,
            session_key="current-only",
        )
        self.assertIn("验证注销", bot.run.call_args_list[1].args[0])
        self.assertEqual(plan.findings, [])
        self.assertEqual(plan.targets[0]["pointRefs"], [{"stage": "case_names", "pointId": "P1"}])

    async def test_modify_uses_adopted_draft_and_retains_original_once(self):
        from testing_agent_ai_worker.historical_test_case_artifacts import (
            VERIFICATION_RUN_RESULT,
            verification_run_header,
        )

        from ..requirement_analysis.test_history_verification import (
            batch,
            case_body,
            frozen_input,
            response,
        )

        original = case_body("old")
        source = batch("one", original)
        frozen = frozen_input([source], [original])
        frozen.update(
            schemaVersion="0.3",
            reviewContext={
                "caseImpacts": {"old": ["impact-one"]},
                "confirmedItems": {"r": "允许修改地址"},
            },
        )
        draft = {
            "caseId": "old",
            "title": "未签收时可修改地址",
            "module": "订单",
            "preconditions": ["订单未签收"],
            "steps": [{"action": "修改地址", "expected": "保存新地址成功"}],
        }
        verification = {
            **verification_run_header(VERIFICATION_RUN_RESULT, frozen),
            "schemaVersion": "0.3",
            "drafts": [draft],
            "batches": [{"firstPass": response(source), "fullCasePass": None}],
        }
        bot = AsyncMock()
        bot.__aenter__.return_value = bot
        bot.run.return_value = json.dumps({"groups": [group(["P1"], "订单", "F1")]})
        plan = await plan_case_generation(
            functional=planning_points(traceable_modules("订单")),
            material="{}",
            history={"input": frozen, "verification": verification},
            factory=lambda **_: bot,
            config_path=None,
            workspace=None,
            session_key="s",
        )
        prompt = bot.run.call_args.args[0]
        self.assertIn("保存新地址成功", prompt)
        self.assertIn("不允许修改", prompt)
        self.assertEqual(plan.targets, [])
        self.assertEqual(plan.findings[0]["draft"], draft)
        self.assertEqual(plan.findings[0]["original"], original)
        self.assertNotIn("case", plan.findings[0])
        self.assertEqual(len(plan.findings[0]["pointRefs"]), 1)

    async def test_planning_keeps_confirmed_assertions_from_each_source_point(self):
        artifact = traceable_modules("导出", "导出")
        assertions = {"expectedResult": "保留空白列"}
        artifact["testPoints"][1]["confirmedCriteria"] = assertions
        names = json.dumps(artifact, ensure_ascii=False)
        bot = AsyncMock()
        bot.__aenter__.return_value = bot
        bot.run.return_value = json.dumps({"groups": [group(["P1", "P2"], "导出")]})
        with patch(
            "testing_agent_ai_worker.tasks.functional_case_generate.case_planning._history_inputs",
            return_value=([], []),
        ):
            plan = await plan_case_generation(
                functional=planning_points(artifact),
                material="{}",
                history={},
                factory=lambda **_: bot,
                config_path=None,
                workspace=None,
                session_key="s",
            )
        self.assertIn(json.dumps(assertions, ensure_ascii=False), bot.run.call_args.args[0])
        points = _build_model_batches(names, plan)[0]["payload"]["testPoints"]
        self.assertEqual([p["id"] for p in points], ["P1", "P2"])
        self.assertEqual(points[1]["confirmedCriteria"], assertions)

    def test_planning_routes_only_new_scenarios_to_module_batches(self):
        points = {
            "P1": point("P1", "导出"),
            "P2": point("P2", "清洗"),
            "P3": point("point-1", None, history=True),
            "P4": point("point-2", None, history=True),
        }
        findings = {"F1": finding("C1", "reuse"), "F2": finding("C2", "modify")}
        plan = _materialize_plan(
            [group(["P1", "P3"], "导出", "F1"), group(["P4"], "导出", "F2"), group(["P2"], "清洗")],
            points,
            findings,
        )
        batches = _build_model_batches(json.dumps(traceable_modules("导出", "清洗")), plan)
        self.assertEqual([batch["model_name"] for batch in batches], ["清洗"])
        self.assertEqual([target["id"] for target in batches[0]["targets"]], ["P2"])
        self.assertEqual([entry["decision"] for entry in plan.findings], ["reuse", "modify"])
        self.assertEqual(len(plan.findings[0]["pointRefs"]), 2)

    def test_dropped_points_and_invalidated_case_reuse_are_rejected(self):
        points = {"P1": point("P1", "导出")}
        findings = {"F1": finding("C1", "reuse"), "F2": finding("C1", "invalidate")}
        with self.assertRaisesRegex(ValueError, "遗漏"):
            _materialize_plan([], points, findings)
        with self.assertRaisesRegex(ValueError, "只能匹配"):
            _materialize_plan([group(["P1"], "导出", "F1")], points, findings)

    async def test_all_reused_points_return_a_valid_empty_cases_list(self):
        plan = _materialize_plan(
            [group(["P1"], "导出", "F1")],
            {"P1": planning_points(traceable_modules("导出"))[0]},
            {"F1": finding("C1", "reuse")},
        )
        module_factory = AsyncMock(side_effect=AssertionError("无需调用模块生成"))
        with patch(
            "testing_agent_ai_worker.tasks.functional_case_generate.detailed_batches.plan_case_generation",
            new=AsyncMock(return_value=plan),
        ):
            result = await run_functional_detailed_case_batches(
                requirement_analysis_json="{}",
                case_names_json=json.dumps(traceable_modules("导出")),
                session_key="s",
                skill_name="generate",
                source_text="{}",
                history_planning={},
                from_config=module_factory,
            )
        self.assertEqual(json.loads(result)["assertionEvidence"][0]["status"], "historical")
        self.assertEqual(plan.findings[0]["coveredAssertionIds"], ["P1.a1"])
        module_factory.assert_not_called()

    async def test_frozen_module_overrides_echo_without_retry_or_wrong_dispatch(self):
        artifact = traceable_modules("采集员与作业绑定管理")
        for echo in ("采集员与作业绑定关系管理", None, "", "  ", "omit"):
            with self.subTest(echo=echo):
                answer = group(["P1"], echo)
                if echo == "omit":
                    del answer["module"]
                bot = AsyncMock()
                bot.__aenter__.return_value = bot
                bot.run.return_value = json.dumps({"groups": [answer]})
                plan = await plan_case_generation(
                    functional=planning_points(artifact),
                    material="{}",
                    history=None,
                    factory=lambda **_: bot,
                    config_path=None,
                    workspace=None,
                    session_key="plan",
                )
                bot.run.assert_awaited_once()
                batches = _build_model_batches(json.dumps(artifact), plan)
                self.assertEqual(batches[0]["model_name"], "采集员与作业绑定管理")
                self.assertEqual(plan.targets[0]["module"], "采集员与作业绑定管理")

    def test_representative_is_first_not_first_in_input_or_model_module(self):
        points = {"P1": point("a", "订单"), "P2": point("b", "退款")}
        suggested = group(["P2", "P1"], "订单")
        target = _materialize_plan([suggested], points, {}).targets[0]
        self.assertEqual(target["module"], "退款")
        self.assertEqual([r["pointId"] for r in target["pointRefs"]], ["b", "a"])
        self.assertEqual(suggested["module"], "订单")

    def test_unfrozen_history_only_still_needs_module(self):
        points = {"P1": point("h", None, history=True)}
        for value in (None, "", "  "):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "历史补测"):
                _materialize_plan([group(["P1"], value)], points, {})
        self.assertEqual(
            _materialize_plan([group(["P1"], "报表")], points, {}).targets[0]["module"], "报表"
        )

    def test_mixed_representative_is_skill_owned_but_invalid_ids_are_blocked(self):
        points = {"P1": point("a", "订单"), "P2": point("h", None, history=True)}
        mixed = _materialize_plan([group(["P2", "P1"], "报表")], points, {})
        self.assertEqual(mixed.targets[0]["pointRefs"][0]["pointId"], "h")
        self.assertEqual(mixed.targets[0]["module"], "订单")
        for ids, expected in [
            (["P1", "P1"], "重复"),
            (["P3"], "未知"),
            (["P1"], "遗漏"),
        ]:
            with self.subTest(ids=ids), self.assertRaisesRegex(ValueError, expected):
                _materialize_plan([group(ids, "错误模块")], points, {})
        with self.assertRaisesRegex(ValueError, "只能匹配"):
            _materialize_plan([group(["P1", "P2"], "错误模块", "不存在")], points, {})

    async def test_regrouped_history_uses_original_frozen_module(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.coverage_inputs import (
            library_findings,
            verify_matches,
        )

        from .test_coverage_reconciliation import stored

        points = {"P1": point("a", "订单"), "P2": point("h", None, history=True)}
        findings = {"L1": library_findings([stored("a")])[0]}
        review = AsyncMock(return_value=json.dumps({"verified": ["P1"], "gaps": {"P2": "缺失"}}))
        groups = await verify_matches(
            [group(["P1", "P2"], "错误模块", "L1")], points, findings, review
        )
        plan = _materialize_plan(groups, points, findings)
        self.assertEqual([(t["id"], t["module"]) for t in plan.targets], [("P2", "订单")])
