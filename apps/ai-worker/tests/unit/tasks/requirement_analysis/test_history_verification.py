import json
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace

from testing_agent_ai_worker.agent.base import AgentResult
from testing_agent_ai_worker.config.models import PiConfig
from testing_agent_ai_worker.historical_test_case_artifacts import (
    VERIFICATION_BATCH_INPUT,
    VERIFICATION_RUN_INPUT,
    verification_run_header,
)
from testing_agent_ai_worker.models.execution import TaskStatus
from testing_agent_ai_worker.models.task import Task, TaskPayload
from testing_agent_ai_worker.tasks.requirement_analysis.executor import RequirementAnalysisExecutor

IDENTITY = {
    "requirementId": "current",
    "materialSnapshotId": "material",
    "impactResultId": "adopted-relations",
}


def case_body(case_id):
    return {
        "caseId": case_id,
        "caseSnapshotId": f"snapshot-{case_id}",
        "requirementId": "history",
        "suiteId": "history-suite",
        "module": "订单",
        "title": "订单地址规则",
        "contentScope": "full_case",
        "preconditions": [],
        "steps": [
            {"position": 1, "action": "打开地址", "expected": "显示原地址"},
            {"position": 2, "action": "修改地址", "expected": "不允许修改"},
        ],
    }


def batch(batch_id, case=None):
    return {
        **verification_run_header(VERIFICATION_BATCH_INPUT, IDENTITY),
        "batchId": batch_id,
        "impact": {
            "impactId": f"impact-{batch_id}",
            "ruleEffect": "changed",
            "scope": {"roles": [], "states": ["已发货"], "conditions": []},
            "previousRule": "已发货禁止修改地址",
            "currentRule": "已发货未签收允许修改",
            "changeSummary": "扩大地址可修改范围",
        },
        "candidateCases": [{**case, "contentScope": "matched_excerpt", "steps": case["steps"][1:]}]
        if case
        else [],
    }


def frozen_input(batches, cases):
    return {
        **verification_run_header(VERIFICATION_RUN_INPUT, IDENTITY),
        "batches": batches,
        "fullCases": {case["caseId"]: case for case in cases},
    }


def response(source, *, request_full=False):
    return {
        **verification_run_header("historical_test_case_verification", source),
        "batchId": source["batchId"],
        "impactId": source["impact"]["impactId"],
        "caseFindings": [
            {
                "caseId": case["caseId"],
                "caseSnapshotId": case["caseSnapshotId"],
                "decision": "needs_confirmation" if request_full else "modify",
                "evidence": [{"kind": "step", "position": 2}],
                "reason": "原预期与新规则不同",
                "modificationHint": None if request_full else "修改为允许保存",
                "needsFullCase": request_full,
            }
            for case in source["candidateCases"]
        ],
        "supplementalScenarios": [],
    }


class HistoricalVerificationStageTests(unittest.TestCase):
    def execute(self, source, runner, progress, previous=None, extra=""):
        task = Task(
            task_id="worker",
            attempt_id="verify-attempt",
            task_type="requirement_analysis",
            current_stage="historical_test_case_verification",
            checkpoint_enabled=True,
            requirement_id=IDENTITY["requirementId"],
            payload=TaskPayload(source_content=json.dumps(source)),
        )
        if previous:
            task.config_json = json.dumps(
                {
                    "revisionInstruction": "重新核验",
                    "historicalTestCaseVerification": previous,
                    "revisionAttachments": [{"fileId": "old"}],
                }
            )
            task.payload.extra_instruction = extra
        with tempfile.TemporaryDirectory() as root:
            executor = RequirementAnalysisExecutor(
                agent_config=PiConfig(runtime_root=root),
                skill_runner=runner,
                attachment_downloader=SimpleNamespace(
                    download=lambda **_: [{"sourcePath": "/tmp/old.png"}]
                ),
            )
            return executor.execute(task, datetime.now().astimezone(), progress.append)

    def test_batches_use_independent_sessions_and_expand_only_requested_cases(self):
        old_a, old_b = case_body("a"), case_body("b")
        initial = batch("batch-1", old_a)
        initial["candidateCases"].extend(batch("other", old_b)["candidateCases"])
        source = frozen_input([initial, batch("batch-2")], [old_a, old_b])
        calls, progression = [], []

        async def runner(**kwargs):
            payload = json.loads(kwargs["input_text"])
            calls.append((kwargs, payload))
            artifact = response(payload)
            if kwargs["session_key"].endswith("batch-1:firstPass"):
                artifact["caseFindings"][0].update(
                    decision="needs_confirmation", modificationHint=None, needsFullCase=True
                )
            elif payload["batchId"] == "batch-2":
                del artifact["supplementalScenarios"]
                artifact["schemaVersion"] = "0.2"
                artifact["supplementalPoints"] = [
                    {"pointId": "point-1", "title": "验证已发货未签收的订单可以修改地址"}
                ]
            return artifact

        result = self.execute(source, runner, progression)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(len({call["session_key"] for call, _ in calls}), 3)
        self.assertTrue(
            all(call["skill_name"] == "mtx-verify-historical-test-cases" for call, _ in calls)
        )
        excerpt = calls[0][1]["candidateCases"]
        self.assertEqual([case["contentScope"] for case in excerpt], ["matched_excerpt"] * 2)
        self.assertEqual([len(case["steps"]) for case in excerpt], [1, 1])
        self.assertEqual(calls[1][1]["candidateCases"], [old_a])
        self.assertEqual(calls[2][1]["candidateCases"], [])
        self.assertEqual(len(progression), 3)
        artifact = json.loads(result.output_yaml)
        self.assertEqual(artifact["batches"][0]["fullCasePass"]["caseFindings"][0]["caseId"], "a")
        self.assertIsNone(artifact["batches"][1]["fullCasePass"])
        self.assertEqual(
            artifact["batches"][1]["firstPass"]["supplementalPoints"],
            [{"pointId": "point-1", "title": "验证已发货未签收的订单可以修改地址"}],
        )

        for extra in (" 重新核验 ", "独立补充"):
            calls.clear()
            self.execute(source, runner, [], previous=artifact, extra=extra)
            self.assertEqual(len(calls), 3)
            for call, _ in calls:
                self.assertEqual(call["extra_instruction"].count("重新核验"), 1)
                self.assertEqual(
                    call["extra_instruction"].count("独立补充"), int(extra == "独立补充")
                )
                self.assertEqual(call["media"], ["/tmp/old.png"])

    def test_empty_adopted_relation_result_succeeds_without_model_call(self):
        result = self.execute(frozen_input([], []), lambda **_: self.fail("unexpected call"), [])
        self.assertEqual(json.loads(result.output_yaml)["batches"], [])

    def test_final_answer_wrapped_in_prose_or_fence_is_accepted(self):
        old = case_body("old")
        artifact = response(batch("batch-1", old))
        body = json.dumps(artifact)
        replies = {
            "bare": body,
            "fence": f"```json\n{body}\n```",
            "prose": f"校验通过。正式响应如下：\n\n```json\n{body}\n```",
        }
        for shape, content in replies.items():
            with self.subTest(shape):
                result = self.execute(
                    frozen_input([batch("batch-1", old)], [old]),
                    lambda **_: AgentResult(content=content, finish_reason="stop"),
                    [],
                )
                self.assertEqual(result.status, TaskStatus.SUCCESS)
                self.assertEqual(
                    json.loads(result.output_yaml)["batches"][0]["firstPass"], artifact
                )

    def test_excerpt_cannot_return_invalidation(self):
        old = case_body("old")

        def runner(**kwargs):
            artifact = response(json.loads(kwargs["input_text"]))
            artifact["caseFindings"][0].update(decision="invalidate", modificationHint=None)
            return artifact

        with self.assertRaisesRegex(ValueError, "批次结果未通过"):
            self.execute(frozen_input([batch("batch-1", old)], [old]), runner, [])

    def test_joint_decision_and_audited_points_have_one_owner(self):
        old = case_body("old")
        first, second = batch("one", old), batch("two")
        second["impact"]["ruleEffect"] = "supplemented"
        source = frozen_input([first, second], [old])
        source.update(
            schemaVersion="0.2",
            reviewContext={
                "caseImpacts": {"old": ["impact-one", "impact-two"]},
                "confirmedItems": {"rule": "允许修改地址", "exclude": "本期不关注历史订单"},
            },
        )
        calls = []

        def runner(**kw):
            data = json.loads(kw["input_text"])
            calls.append(data.get("mode", "case"))
            if "mode" not in data:
                self.assertIn("本期不关注历史订单", kw["extra_instruction"])
                self.assertIn("impact-two", kw["extra_instruction"])
                self.assertIn('"mode": "comprehensive"', kw["extra_instruction"])
                self.assertNotIn("每条用例综合全部相关规则", kw["extra_instruction"])
                value = response(data, request_full=len(calls) == 1)
                del value["supplementalScenarios"]
                return dict(value, schemaVersion="0.2", supplementalPoints=[])
            self.assertEqual(len(data["coverage"]), 1)
            self.assertEqual(data["coverage"][0]["decision"], "modify")
            point = {"title": "验证未签收时允许修改地址", "itemIds": ["rule"]}
            return {
                "groups": [
                    {"impactId": "impact-one", "points": [point] if data["mode"] == "plan" else []},
                    {"impactId": "impact-two", "points": [point]},
                ]
            }

        result = json.loads(self.execute(source, runner, []).output_yaml)
        self.assertEqual(calls, ["case", "case", "plan", "audit"])
        self.assertEqual(result["batches"][0]["firstPass"]["supplementalPoints"], [])
        self.assertEqual(
            result["batches"][1]["firstPass"]["supplementalPoints"],
            [{"pointId": "point-1", "title": "验证未签收时允许修改地址"}],
        )

    def test_joint_review_rejects_duplicate_case_or_missing_rule_before_model(self):
        old = case_body("old")
        for batches, links in [
            ([batch("one", old), batch("two", old)], ["impact-one", "impact-two"]),
            ([batch("one", old)], ["impact-one", "missing"]),
        ]:
            source = frozen_input(batches, [old])
            source.update(
                schemaVersion="0.2",
                reviewContext={
                    "caseImpacts": {"old": links},
                    "confirmedItems": {"r": "允许修改地址"},
                },
            )
            with self.assertRaisesRegex(ValueError, "综合核验"):
                self.execute(source, lambda **_: self.fail("unexpected call"), [])

    def test_invalid_audit_never_publishes_draft(self):
        source = frozen_input([batch("one"), batch("two")], [])
        source.update(
            schemaVersion="0.2",
            reviewContext={"caseImpacts": {}, "confirmedItems": {"r": "允许修改地址"}},
        )
        for issue in ["重复", "遗漏", "依据"]:

            def runner(**kw):
                reviewing = json.loads(kw["input_text"])["mode"] == "audit"
                groups = [
                    {"impactId": "impact-one", "points": []},
                    {"impactId": "impact-two", "points": []},
                ]
                if reviewing:
                    groups[0]["points"] = [{"title": "验证修改地址", "itemIds": ["r"]}]
                    if issue == "重复":
                        groups[1]["points"] = [{"title": "验证 修改地址。", "itemIds": ["r"]}]
                    elif issue == "遗漏":
                        groups.pop()
                    else:
                        groups[0]["points"][0]["itemIds"] = ["unknown"]
                return {"groups": groups}

            with self.assertRaisesRegex(ValueError, issue):
                self.execute(source, runner, [])

    def test_complete_first_pass_can_retire_original_goal_but_cannot_request_again(self):
        old = case_body("old")
        first = batch("one", old)
        first["candidateCases"] = [old]
        first["impact"].update(
            ruleEffect="retired",
            previousRule="已发货订单允许变更地址",
            currentRule=None,
            changeSummary="移除发货后改址操作",
        )
        source = frozen_input([first], [old])
        source.update(
            schemaVersion="0.2",
            reviewContext={
                "caseImpacts": {"old": ["impact-one"]},
                "confirmedItems": {"r": "移除发货后改址操作"},
            },
        )
        calls = []

        def runner(**kw):
            data = json.loads(kw["input_text"])
            calls.append(data.get("mode", "case"))
            if data.get("mode") == "retirementReview":
                self.assertEqual(data["cases"], [old])
                self.assertNotIn("caseFindings", data)
                return {
                    "reviews": [
                        {
                            "caseId": "old",
                            "decision": "invalidate",
                            "itemIds": ["r"],
                            "reason": "改址已取消",
                        }
                    ]
                }
            if "mode" in data:
                self.assertEqual(data["coverage"], [])
                return {"groups": [{"impactId": "impact-one", "points": []}]}
            self.assertEqual(data["candidateCases"], [old])
            value = response(data)
            del value["supplementalScenarios"]
            value["caseFindings"][0].update(
                decision="invalidate", reason="已移除原操作", modificationHint=None
            )
            return dict(value, schemaVersion="0.2", supplementalPoints=[])

        result = json.loads(self.execute(source, runner, []).output_yaml)["batches"][0]
        self.assertEqual(calls, ["case", "retirementReview", "plan", "audit"])
        self.assertIsNone(result["fullCasePass"])
        self.assertEqual(result["firstPass"]["caseFindings"][0]["decision"], "invalidate")
        with self.assertRaisesRegex(ValueError, "批次结果未通过"):
            self.execute(
                source, lambda **kw: response(json.loads(kw["input_text"]), request_full=True), []
            )

    def test_first_pass_full_label_cannot_hide_missing_or_altered_steps(self):
        old = case_body("old")
        first = batch("one", old)
        source = frozen_input([first], [old])
        source.update(
            schemaVersion="0.2",
            reviewContext={"caseImpacts": {"old": ["impact-one"]}, "confirmedItems": {"r": "规则"}},
        )
        for steps in (
            old["steps"][1:],
            [old["steps"][0], dict(old["steps"][1], expected="伪造预期")],
        ):
            first["candidateCases"] = [dict(old, steps=steps)]
            with self.assertRaisesRegex(ValueError, "全文与冻结完整快照不一致"):
                self.execute(source, lambda **_: self.fail("unexpected call"), [])

    def test_retirement_review_requires_direct_evidence_and_can_veto(self):
        old = case_body("old")
        first = batch("one", old)
        source = frozen_input([first], [old])
        source.update(
            schemaVersion="0.2",
            reviewContext={
                "caseImpacts": {"old": ["impact-one"]},
                "confirmedItems": {"r": "签收后不能改址"},
            },
        )
        review = {
            "caseId": "old",
            "decision": "needs_confirmation",
            "itemIds": [],
            "reason": "订单未签收时的改址条件仍需确认",
        }

        def runner(**kw):
            data = json.loads(kw["input_text"])
            if data.get("mode") == "retirementReview":
                return {"reviews": [review]}
            if "mode" in data:
                return {"groups": [{"impactId": "impact-one", "points": []}]}
            excerpt = data["candidateCases"][0]["contentScope"] == "matched_excerpt"
            out = response(data, request_full=excerpt)
            if not excerpt:
                out["caseFindings"][0].update(decision="invalidate", modificationHint=None)
            del out["supplementalScenarios"]
            return dict(out, schemaVersion="0.2", supplementalPoints=[])

        pair = json.loads(self.execute(source, runner, []).output_yaml)["batches"][0]
        final = pair["fullCasePass"]["caseFindings"][0]
        self.assertEqual(final["decision"], "needs_confirmation")
        self.assertIn(review["reason"], final["reason"])
        review.update(decision="invalidate")
        with self.assertRaisesRegex(ValueError, "缺少明确取消依据"):
            self.execute(source, runner, [])
        review.update(itemIds=["unknown"])
        with self.assertRaisesRegex(ValueError, "未知材料"):
            self.execute(source, runner, [])

    def test_drafts_are_generated_only_for_final_modify_and_verified(self):
        old = case_body("old")
        untouched = case_body("other")
        first = batch("one", old)
        first["candidateCases"].extend(batch("one", untouched)["candidateCases"])
        source = frozen_input([first], [old, untouched])
        source.update(
            schemaVersion="0.3",
            reviewContext={
                "caseImpacts": {"old": ["impact-one"], "other": ["impact-one"]},
                "confirmedItems": {"r": "允许已发货未签收订单改址"},
            },
        )
        calls = []

        def runner(**kw):
            data = json.loads(kw["input_text"])
            calls.append(data.get("mode", "case"))
            if data.get("mode") == "draftReview":
                draft = data["cases"][0]["draft"]
                self.assertEqual(data["cases"][0]["case"], old)
                if "instruction" not in data:
                    return {"accepted": ["old"], "drafts": [draft]}
                return {"accepted": [], "drafts": [dict(draft, title="已发货未签收时改址")]}
            if data.get("mode") == "draft":
                self.assertEqual([item["case"] for item in data["cases"]], [old])
                self.assertEqual(data["cases"][0]["finding"]["decision"], "modify")
                self.assertIn("impact-one", data["impacts"])
                if "instruction" not in data:
                    return {"drafts": []}
                return {
                    "drafts": [
                        dict(
                            caseId="old",
                            module="订单",
                            title="签收前改址",
                            preconditions=["已发货未签收"],
                            steps=[dict(position=1, action="修改地址", expected="保存成功")],
                        )
                    ]
                }
            if "mode" in data:
                return {"groups": [{"impactId": "impact-one", "points": []}]}
            value = response(data)
            del value["supplementalScenarios"]
            value["caseFindings"][1].update(decision="reuse", modificationHint=None)
            return dict(value, schemaVersion="0.2", supplementalPoints=[])

        result = json.loads(self.execute(source, runner, []).output_yaml)
        self.assertEqual(
            calls, ["case", "plan", "audit", "draft", "draft", "draftReview", "draftReview"]
        )
        self.assertEqual(result["drafts"][0]["title"], "已发货未签收时改址")
        self.assertEqual(result["schemaVersion"], "0.3")
        self.assertEqual(
            result["drafts"][0]["steps"], [{"action": "修改地址", "expected": "保存成功"}]
        )
        from testing_agent_ai_worker.historical_test_case_artifacts import (
            validate_verification_run_output,
        )

        draft = result["drafts"][0]
        for drafts in (
            [],
            [draft, draft],
            [dict(draft, caseId="other")],
            [dict(draft, steps=[])],
            [dict(draft, steps=[dict(action="提交", expected=" ")])],
            [dict(draft, caseId="unknown")],
            [
                dict(
                    draft,
                    title=old["title"],
                    preconditions=[],
                    steps=[dict(action=i["action"], expected=i["expected"]) for i in old["steps"]],
                )
            ],
        ):
            with self.assertRaises(ValueError):
                validate_verification_run_output(dict(result, drafts=drafts), source)
