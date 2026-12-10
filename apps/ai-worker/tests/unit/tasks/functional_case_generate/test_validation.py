import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.tasks.functional_case_generate.chain import (
    run_functional_chain,
)
from testing_agent_ai_worker.tasks.functional_case_generate.detailed_batches import (
    run_functional_detailed_case_batches,
)
from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
    OutputValidationError,
    ValidationContext,
    context,
    generate_validated,
    validate_output,
)
from tests.unit.tasks.functional_case_generate.fixtures import (
    analysis,
    case,
    material,
    traceable_modules,
    traceable_points,
)


class ContractsTests(unittest.TestCase):
    def test_old_analysis_format_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_output("requirement_analysis", json.dumps({"functionalOverview": {}}))

    def test_all_three_valid_and_required_nullable(self):
        for stage, output in [
            ("requirement_analysis", analysis()),
            ("traceable_case_names", traceable_points()),
            ("detailed_cases", {"cases": [case()]}),
        ]:
            self.assertEqual(json.loads(validate_output(stage, json.dumps(output))), output)
        data = analysis()
        del data["testObjects"]
        with self.assertRaises(ValueError):
            validate_output("requirement_analysis", json.dumps(data))

    def test_strict_json(self):
        for text in [
            '{"cases":',
            '{"cases":[],"cases":[]}',
            '{"cases":NaN}',
            '{"cases":Infinity}',
            'before {"cases":[]}',
            '```json\n{"cases":[]}',
        ]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                validate_output("detailed_cases", text)
        self.assertEqual(
            validate_output("detailed_cases", ' ```json\n{"cases":[]}\n``` '),
            '{"cases":[]}',
        )

    def test_case_fields_and_relationships(self):
        for changes in [
            {"priority": 2},
            {"priority": "P0"},
            {"extra": True},
            {"case_title": " "},
            {"case_type": "wrong"},
            {"test_steps": []},
            {"expected_results": ["2. bad numbering"]},
            {"test_steps": ["1. a", "2. b"]},
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_output("detailed_cases", json.dumps({"cases": [{**case(), **changes}]}))
        with self.assertRaises(ValueError):
            validate_output("detailed_cases", json.dumps({"cases": [case(), case()]}))

    def test_model_supplied_case_id_is_dropped(self):
        output = validate_output(
            "detailed_cases",
            json.dumps({"cases": [{**case(), "case_id": "C001"}]}),
        )
        self.assertNotIn("case_id", json.loads(output)["cases"][0])

    def test_ids_and_references(self):
        data = analysis()
        obj = {
            "id": "TO1",
            "name": "记录",
            "type": "数据",
            "description": "关注记录",
            "sourceBlockIds": ["b1"],
            "basisStatus": "confirmed",
        }
        data["testObjects"] = [obj, obj]
        with self.assertRaises(ValueError):
            validate_output("requirement_analysis", json.dumps(data))
        data["testObjects"] = [obj]
        data["impactAreas"] = [
            {
                "id": "I1",
                "area": "记录",
                "impact": "影响",
                "testObjectIds": ["missing"],
                "sourceBlockIds": ["b1"],
                "basisStatus": "inferred",
            }
        ]
        with self.assertRaisesRegex(ValueError, "testObjectIds"):
            validate_output("requirement_analysis", json.dumps(data))
        data["impactAreas"][0]["testObjectIds"] = ["TO1"]
        with self.assertRaisesRegex(ValueError, "material block"):
            validate_output(
                "requirement_analysis",
                json.dumps(data),
                material={"materialBlocks": [], "questions": []},
            )
        material = {"materialBlocks": [{"id": "b1"}], "questions": []}
        self.assertEqual(
            json.loads(
                validate_output("requirement_analysis", json.dumps(data), material=material)
            ),
            data,
        )


class RepairTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_business_facts_fail_without_format_repair(self):
        calls, events = [], []

        async def generate(prompt):
            calls.append(prompt)
            return "CLARIFICATION_REQUIRED: 缺少转换结果字段及失败提示，无法判定转换数据操作的预期结果。"

        with tempfile.TemporaryDirectory() as tmp:
            token = context.set(ValidationContext(Path(tmp), events.append))
            try:
                with self.assertRaisesRegex(OutputValidationError, "转换结果字段及失败提示"):
                    await generate_validated(
                        stage="detailed_cases", inputs="input", generate=generate, module="数据转换"
                    )
            finally:
                context.reset(token)
            self.assertEqual(len(calls), 1)
            self.assertEqual(events[-1]["repairAttempt"], 0)
            diagnostic = json.loads(next(Path(tmp).rglob("attempt-*.json")).read_text())
            self.assertEqual(diagnostic["code"], "clarification_required")

    async def test_repairs_each_stage_and_removes_successful_diagnostics(self):
        for stage, valid in [
            ("requirement_analysis", analysis()),
            ("traceable_case_names", traceable_points()),
            ("detailed_cases", {"cases": [case()]}),
        ]:
            calls, events = [], []

            async def generate(prompt):
                calls.append(prompt)
                return '{"broken":' if len(calls) == 1 else json.dumps(valid)

            with tempfile.TemporaryDirectory() as tmp:
                token = context.set(ValidationContext(Path(tmp), events.append))
                try:
                    output = await generate_validated(
                        stage=stage, inputs="原始输入及本轮优化要求", generate=generate
                    )
                finally:
                    context.reset(token)
                self.assertEqual(json.loads(output), valid)
                self.assertEqual(len(calls), 2)
                self.assertIn('"path": "$"', calls[1])
                self.assertIn("原始输入及本轮优化要求", calls[1])
                self.assertEqual(events[-1]["repairAttempt"], 1)
                self.assertEqual(list(Path(tmp).rglob("attempt-*.json")), [])

    async def test_limit_transport_and_truncation(self):
        for kind, count in [("format", 3), ("network", 1), ("length", 1)]:
            calls = []

            async def generate(prompt):
                calls.append(prompt)
                if kind == "network":
                    raise ConnectionError("unavailable")
                return SimpleNamespace(
                    content="broken",
                    finish_reason="length" if kind == "length" else None,
                )

            with self.assertRaises((OutputValidationError, ConnectionError)):
                await generate_validated(
                    stage="traceable_case_names", inputs="input", generate=generate
                )
            self.assertEqual(len(calls), count)

    async def test_error_feedback_caps_and_specific_path(self):
        calls = []
        bad = {"cases": [{**case(), "priority": 2, "case_title": "x" * 500}] * 30}

        async def generate(prompt):
            calls.append(prompt)
            return json.dumps(bad if len(calls) == 1 else {"cases": [case()]})

        await generate_validated(stage="detailed_cases", inputs="input", generate=generate)
        feedback = calls[1].split("【校验问题，最多列出20项】\n")[1].split("\n请保留")[0]
        errors = json.loads(feedback)
        self.assertEqual(len(errors), 20)
        self.assertEqual(errors[0]["path"], "$.cases[0].priority")
        # Issues name the location and the rule; model output is not echoed into them.
        self.assertTrue(all(item["actual"] == "" for item in errors))

    async def test_validation_failure_names_the_location_without_model_output(self):
        bad = {"cases": [{**case(), "priority": "9", "case_title": "SECRET-TITLE"}]}

        async def generate(prompt):
            return json.dumps(bad)

        with self.assertRaises(OutputValidationError) as caught:
            await generate_validated(
                stage="detailed_cases",
                module="登录",
                batch=1,
                inputs="input",
                generate=generate,
            )

        # The final failure reaches the user: it says where validation gave up and nothing else.
        self.assertIsInstance(caught.exception, UserFacingError)
        self.assertEqual(
            str(caught.exception),
            "detailed_cases/登录 输出校验失败（共 3 次调用）：$.cases[0].priority（literal_error）",
        )
        self.assertNotIn("SECRET-TITLE", str(caught.exception))

    async def test_revision_repairs_bad_references_and_drops_unconfirmed_criteria(self):
        draft = traceable_points()
        point = draft["testPoints"][0]
        point["confirmedCriteria"] = {"expectedResult": "已审核材料里的预期"}
        calls = []

        async def generate(prompt):
            calls.append(prompt)
            point["riskIds"] = ["unknown-risk"] if len(calls) == 1 else []
            return json.dumps(draft)

        output = await generate_validated(
            stage="traceable_case_names",
            inputs="input",
            generate=generate,
            material=material(),
            analysis=analysis(),
            point_revision={"instruction": "补齐登录测试点", "previousCriteria": {}},
        )
        self.assertEqual(len(calls), 2)
        self.assertIn("riskIds 引用了不存在的标识", calls[1])
        self.assertEqual(json.loads(output), traceable_points())

    async def test_batch_duplicate_repairs_later_batch_no_partial_publish(self):
        calls, progress = [], []

        class Bot:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def run(self, prompt, **kwargs):
                calls.append(prompt)
                return json.dumps({"cases": [case("first" if len(calls) < 3 else "second")]})

        result = await run_functional_detailed_case_batches(
            requirement_analysis_json="{}",
            case_names_json=json.dumps(traceable_modules("A", "B")),
            session_key="test",
            skill_name="mtx-generate-solution-test-cases",
            from_config=lambda **kw: Bot(),
            on_progress=lambda *args: progress.append(args),
        )
        self.assertEqual(len(calls), 3)
        self.assertIn("duplicate", calls[2])
        self.assertEqual(len(json.loads(result)["cases"]), 2)
        self.assertTrue(all(p[0] == "" for p in progress))

    async def test_full_chain_validates_before_stage_callback(self):
        calls, outputs = [], []

        class Bot:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def run(self, prompt, **kwargs):
                calls.append(prompt)
                if "本次审查类型" in prompt:
                    return json.dumps({"issues": []})
                if "mtx-analyze-functional-requirements" in prompt:
                    return "bad" if len(calls) == 1 else json.dumps(analysis())
                if "mtx-generate-traceable-test-points" in prompt:
                    return json.dumps(traceable_points())
                return json.dumps({"cases": [case()]})

        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "skills/mtx-generate-traceable-test-points/references"
            ref.mkdir(parents=True)
            (ref / "design-audit.md").write_text("审查")
            (ref / "independent-review.md").write_text("审查协议")
            result = await run_functional_chain(
                source_text=json.dumps(material()),
                session_key="test",
                analysis_skill_name="mtx-analyze-functional-requirements",
                case_name_skill_name="mtx-generate-traceable-test-points",
                detailed_case_skill_name="mtx-generate-solution-test-cases",
                workspace=tmp,
                from_config=lambda **kw: Bot(),
                on_requirement_analysis_result=outputs.append,
                on_case_names_result=outputs.append,
            )
        self.assertEqual(len(calls), 6)
        self.assertEqual(len(outputs), 2)
        self.assertEqual(json.loads(outputs[0]), analysis())
        self.assertEqual(json.loads(outputs[1])["reviewStatus"], "independent_reviewed")
        self.assertEqual(len(json.loads(result.detailed_cases_output)["cases"]), 1)

    async def test_noncheckpoint_resume_skips_confirmed_upstream(self):
        calls, outputs = [], []

        class Bot:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def run(self, prompt, **kwargs):
                calls.append(prompt)
                return json.dumps({"cases": [case()]})

        result = await run_functional_chain(
            source_text="需求",
            session_key="retry",
            analysis_skill_name="mtx-analyze-functional-requirements",
            case_name_skill_name="mtx-generate-traceable-test-points",
            detailed_case_skill_name="mtx-generate-solution-test-cases",
            from_config=lambda **kw: Bot(),
            resume_stage="detailed_cases",
            prior_analysis=json.dumps(analysis()),
            prior_case_names=json.dumps(traceable_points()),
            on_requirement_analysis_result=outputs.append,
            on_case_names_result=outputs.append,
        )
        self.assertEqual(len(calls), 1)
        self.assertFalse(outputs)
        self.assertEqual(len(json.loads(result.detailed_cases_output)["cases"]), 1)

    async def test_sdk_errors_do_not_trigger_repairs(self):
        calls = []

        async def generate(prompt):
            calls.append(prompt)
            return SimpleNamespace(content="auth failed", error="auth failed")

        with self.assertRaisesRegex(UserFacingError, "模型调用出错") as caught:
            await generate_validated(
                stage="traceable_case_names", inputs="input", generate=generate
            )
        # Provider error text is never repeated to the user.
        self.assertNotIn("auth failed", str(caught.exception))
        self.assertEqual(len(calls), 1)


class CheckpointValidationTests(unittest.TestCase):
    def test_checkpoint_and_revision_validate_before_waiting_review(self):
        from datetime import datetime
        from unittest.mock import patch

        from testing_agent_ai_worker.config.models import PiConfig
        from testing_agent_ai_worker.models.execution import TaskReporter
        from testing_agent_ai_worker.models.task import Task, TaskPayload
        from testing_agent_ai_worker.tasks.functional_case_generate.executor import (
            FunctionalCaseExecutor,
        )

        for stage, valid, field in [
            ("requirement_analysis", analysis(), "requirementAnalysis"),
            ("case_names", traceable_points(), "caseNames"),
        ]:
            calls, progress, checkpoints = [], [], []

            class Bot:
                async def __aenter__(self):
                    return self

                async def __aexit__(self, *args):
                    pass

                async def run(self, prompt, **kwargs):
                    calls.append(prompt)
                    if "本次审查类型" in prompt:
                        return SimpleNamespace(content=json.dumps({"issues": []}))
                    return SimpleNamespace(
                        content="invalid" if len(calls) == 1 else json.dumps(valid)
                    )

            with (
                tempfile.TemporaryDirectory() as tmp,
                patch(
                    "testing_agent_ai_worker.tasks.functional_case_generate.chain.create_agent",
                    return_value=Bot(),
                ),
            ):
                task = Task(
                    task_id="t",
                    attempt_id="r",
                    generate_task_id="g",
                    task_type="functional_case_generate",
                    project_id="p",
                    sprint_id="s",
                    requirement_id="req",
                    checkpoint_enabled=True,
                    current_stage=stage,
                    config_json=json.dumps(
                        {
                            "requirementAnalysis": analysis(),
                            "caseNames": traceable_points(),
                            "revisionInstruction": "补充异常",
                        }
                    ),
                    payload=TaskPayload(
                        source_type="requirement",
                        source_format="requirement_understanding_json",
                        source_format_version="0.2",
                        source_content=json.dumps(material()),
                    ),
                )
                from testing_agent_ai_worker.agent.paths import resolve_task_workspace

                ref = (
                    resolve_task_workspace(PiConfig(runtime_root=tmp), task)
                    / "skills/mtx-generate-traceable-test-points/references"
                )
                ref.mkdir(parents=True)
                (ref / "design-audit.md").write_text("审查")
                (ref / "independent-review.md").write_text("审查协议")
                result = FunctionalCaseExecutor(agent_config=PiConfig(runtime_root=tmp)).execute(
                    task,
                    datetime.now().astimezone(),
                    TaskReporter(progress.append, checkpoints.append),
                )
                self.assertIsNone(result)
                self.assertEqual(len(calls), 4 if stage == "case_names" else 2)
                self.assertIn("补充异常", calls[1])
                self.assertEqual(len(checkpoints), 1)
                self.assertEqual(checkpoints[0].current_stage, stage)
                expected = dict(valid)
                if stage == "case_names":
                    expected["reviewStatus"] = "independent_reviewed"
                self.assertEqual(json.loads(checkpoints[0].intermediate_json_text)[field], expected)
                self.assertTrue(all(not p.intermediate_json_text for p in progress))
                self.assertNotIn("revisionInstruction", checkpoints[0].intermediate_json_text)
                if stage == "case_names":
                    audit_events = [
                        p
                        for p in progress
                        if p.result_summary_json
                        and json.loads(p.result_summary_json)
                        .get("outputValidation", {})
                        .get("stage")
                        == "case_names"
                    ]
                    self.assertTrue(audit_events)
                    self.assertTrue(all(p.current_stage == "case_names" for p in audit_events))
