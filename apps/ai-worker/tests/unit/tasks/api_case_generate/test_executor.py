import json
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime
from functools import partial
from unittest.mock import Mock

from testing_agent_ai_worker.config.models import PiConfig
from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.models.execution import TaskReporter, TaskStatus
from testing_agent_ai_worker.models.task import Task, TaskPayload
from testing_agent_ai_worker.platform.skills import SkillPreparer
from testing_agent_ai_worker.tasks.api_case_generate.chain import run_api_stage
from testing_agent_ai_worker.tasks.api_case_generate.design_contract import (
    DESIGN_SCHEMA_VERSION,
    DesignValidationError,
    validate_design_object,
)
from testing_agent_ai_worker.tasks.api_case_generate.executor import ApiCaseExecutor
from testing_agent_ai_worker.worker.dispatcher import WorkerTaskDispatcherExecutor
from tests.unit.tasks.api_case_generate.test_api_stages import _Factory
from tests.unit.tasks.api_case_generate.test_design_contract import (
    missing_case,
    tasks_detail,
    yaml_case,
)


def make_api_case_task(*, task_type: str = "api_case_generate") -> Task:
    return Task(
        task_id="task-1",
        attempt_id="run-1",
        generate_task_id="generate-1",
        task_type=task_type,
        project_id="project-1",
        sprint_id="sprint-1",
        requirement_id="requirement-1",
        payload=TaskPayload(
            source_content='{"openapi":"3.0.0"}',
            source_type="openapi",
            target_scope="只处理登录与鉴权接口",
            extra_instruction="帮我生成登录、项目增删改查的用例",
        ),
    )


class ApiCaseExecutorTests(unittest.TestCase):
    def test_execute_returns_failed_result_for_unsupported_task_type(self) -> None:
        task = make_api_case_task(task_type="functional_case_generate")
        executor = ApiCaseExecutor(agent_config=PiConfig())

        result = executor.execute(
            task,
            datetime.fromisoformat("2026-06-23T10:00:00+08:00"),
            lambda progress: None,
        )

        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertIn("functional_case_generate", result.error_message or "")

    def test_invalid_api_snapshots_fail_before_skill_download_or_execution(self) -> None:
        runtime = self.enterContext(tempfile.TemporaryDirectory())
        config = PiConfig(runtime_root=runtime)
        client, runner = Mock(), Mock()
        executor = ApiCaseExecutor(agent_config=config, stage_runner=runner)
        dispatcher = WorkerTaskDispatcherExecutor(
            api_executor=executor,
            functional_executor=Mock(),
            requirement_executor=Mock(),
            skill_preparer=SkillPreparer(client, config, "worker"),
        )
        for version, checkpoint, stage, error in (
            (None, True, "interface_extract", "不支持的 API 工作流版本"),
            ("api_three_stage/2.0", True, "interface_extract", "不支持的 API 工作流版本"),
            ("api_three_stage/1.0", False, "interface_extract", "有效阶段及人工审核"),
            ("api_three_stage/1.0", True, "", "有效阶段及人工审核"),
            ("api_three_stage/1.0", True, "ui_yaml", "有效阶段及人工审核"),
        ):
            with self.subTest(version=version, checkpoint=checkpoint, stage=stage):
                task = make_api_case_task()
                task.checkpoint_enabled = checkpoint
                task.current_stage = stage
                if version is not None:
                    task.payload.metadata["apiWorkflowVersion"] = version
                started_at = datetime.now().astimezone()
                with self.assertRaisesRegex(UserFacingError, error):
                    dispatcher.execute(task, started_at, Mock())
                with self.assertRaisesRegex(UserFacingError, error):
                    executor.execute(task, started_at, Mock())

        self.assertEqual(client.mock_calls, [])
        runner.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class ApiStageExecutionTests(unittest.TestCase):
    def test_generation_revalidates_legacy_frozen_path_coverage(self):
        baseline, item = tasks_detail()
        baseline["method"] = item["method"] = "POST"
        baseline["query"] = {"tenant": "string (必传)"}
        baseline["data"] = {"field": "string (必传)"}
        item["cases"].pop()
        item["cases"].append(missing_case("tasks_detail", "query", "tenant"))
        item["uncovered"] = [
            {
                "kind": "required",
                "section": section,
                "field": field,
                "constraint": "required",
                "reason": "soft_cap",
            }
            for section, field in (("path_params", "/id"), ("data", "/field"))
        ]
        extraction = {"tasks_detail": baseline}
        design = {"schemaVersion": DESIGN_SCHEMA_VERSION, "interfaces": {"tasks_detail": item}}
        with self.assertRaisesRegex(DesignValidationError, "缺少必填缺失用例：data/field"):
            validate_design_object(design, extraction)

        cases = []
        for index, case in enumerate(item["cases"], start=1):
            row = yaml_case(
                index,
                case,
                body={"field": "value"},
                headers={} if index == 2 else {"Authorization": "Bearer {{access_token}}"},
            )
            row.update(bodyType="form", urlTemplate="/tasks/{id}")
            row["query"] = {} if index == 3 else {"tenant": "tenant"}
            cases.append(row)
        factory = _Factory(lambda _: json.dumps({"cases": cases}))
        task = make_api_case_task()
        task.checkpoint_enabled = True
        task.current_stage = "generate"
        task.payload.source_type = "interface_library"
        task.payload.metadata["apiWorkflowVersion"] = "api_three_stage/1.0"
        frozen = {"apiExtraction": extraction, "apiDesign": design}
        task.config_json = json.dumps(frozen)
        runtime = self.enterContext(tempfile.TemporaryDirectory())
        executor = ApiCaseExecutor(
            agent_config=PiConfig(runtime_root=runtime),
            stage_runner=partial(run_api_stage, from_config=factory),
        )
        start = datetime.fromisoformat("2026-06-23T10:00:00+08:00")
        result = executor.execute(task, start, lambda _event: None)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(json.loads(result.intermediate_json_text), frozen)

        for index in (0, 1):
            with self.subTest(missing_evidence=index):
                invalid = deepcopy(frozen)
                invalid["apiDesign"]["interfaces"]["tasks_detail"]["uncovered"].pop(index)
                task.config_json = json.dumps(invalid)
                with self.assertRaisesRegex(DesignValidationError, "缺少必填缺失用例：data/field"):
                    executor.execute(task, start, lambda _event: None)

        invalid = deepcopy(frozen)
        invalid["apiDesign"]["interfaces"]["tasks_detail"]["cases"][1]["patch"]["query"] = [
            {"op": "remove", "path": "/tenant"}
        ]
        task.config_json = json.dumps(invalid)
        with self.assertRaisesRegex(DesignValidationError, r"多余操作：query/tenant \(remove\)"):
            executor.execute(task, start, lambda _event: None)
        self.assertEqual(len(factory.bot.calls), 1)

    def test_extract_design_and_generate_use_approved_inputs(self):
        from tests.unit.tasks.api_case_generate.test_api_stages import design_for

        task = make_api_case_task()
        task.checkpoint_enabled = True
        task.current_stage = "interface_extract"
        task.payload.metadata["apiWorkflowVersion"] = "api_three_stage/1.0"
        extraction = (
            '{"read_one":{"path":"/api/read_one","method":"GET",'
            '"query":{"q":"string (必传) # 关键字"},"response":{"id":"string"}}}'
        )
        outputs = [
            extraction,
            json.dumps(design_for(["read_one"])),
            (
                "cases:\n"
                "  - {name: read_one-正向-全参数, description: 验证完整参数查询成功, "
                "orderNo: 1, method: GET, urlTemplate: /api/read_one, query: {q: value}, "
                "bodyType: none, assertRules: ["
                "{name: a, orderNo: 1, assertSource: status_code, comparator: gte, expectedValue: '200'}, "
                "{name: b, orderNo: 2, assertSource: status_code, comparator: lt, expectedValue: '300'}, "
                "{name: c, orderNo: 3, assertSource: body_jsonpath, targetExpr: $.id, comparator: exists, expectedValue: ''}]}\n"
                "  - {name: read_one-反向-缺少查询参数, description: 验证缺少必填查询参数时请求被拒绝, "
                "orderNo: 2, method: GET, urlTemplate: /api/read_one, query: {}, "
                "bodyType: none, assertRules: ["
                "{name: a, orderNo: 1, assertSource: status_code, comparator: gte, expectedValue: '400'}, "
                "{name: b, orderNo: 2, assertSource: status_code, comparator: lt, expectedValue: '500'}]}\n"
            ),
        ]
        calls = []

        async def stage_runner(**kwargs):
            calls.append(kwargs)
            return outputs[len(calls) - 1]

        executor = ApiCaseExecutor(agent_config=PiConfig(), stage_runner=stage_runner)
        events, checkpoints = [], []
        reporter = TaskReporter(events.append, checkpoints.append)
        start = datetime.fromisoformat("2026-06-23T10:00:00+08:00")
        self.assertIsNone(executor.execute(task, start, reporter))
        self.assertEqual(len(checkpoints), 1)
        self.assertEqual(checkpoints[-1].current_stage, "interface_extract")
        self.assertEqual(calls[0]["stage"], "interface_extract")
        extracted_config = json.loads(checkpoints[-1].intermediate_json_text)
        self.assertIn("apiExtraction", extracted_config)
        self.assertNotIn("apiDesign", extracted_config)

        task.current_stage = "api_design"
        task.config_json = checkpoints[-1].intermediate_json_text
        self.assertIsNone(executor.execute(task, start, reporter))
        self.assertEqual(len(checkpoints), 2)
        self.assertEqual(checkpoints[-1].current_stage, "api_design")
        self.assertEqual(calls[1]["stage"], "api_design")
        design_config = json.loads(checkpoints[-1].intermediate_json_text)
        self.assertIn("apiExtraction", design_config)
        self.assertIn("apiDesign", design_config)
        self.assertIn("read_one", calls[1]["input_text"])

        task.current_stage = "generate"
        task.config_json = checkpoints[-1].intermediate_json_text
        result = executor.execute(task, start, reporter)
        self.assertEqual(len(checkpoints), 2)
        self.assertFalse(any(event.stage_status == "waiting_review" for event in events))
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(calls[2]["stage"], "generate")
        self.assertIn("/api/read_one", calls[2]["input_text"])
        generated_config = json.loads(result.intermediate_json_text)
        self.assertEqual(generated_config["apiDesign"], design_config["apiDesign"])

    def test_stage_revision_supplies_attachments_to_skill(self):
        task = make_api_case_task()
        task.checkpoint_enabled = True
        task.current_stage = "interface_extract"
        task.payload.metadata["apiWorkflowVersion"] = "api_three_stage/1.0"
        task.config_json = json.dumps(
            {
                "apiExtraction": {"login": {"path": "/login", "method": "POST"}},
                "revisionInstruction": "参考截图",
                "revisionAttachments": [{"fileId": "image-1", "filename": "screen.png"}],
            }
        )
        captured = {}

        class Downloader:
            def download(self, **kwargs):
                captured["download"] = kwargs
                return [{"sourcePath": "/tmp/example.png"}]

        async def runner(**kwargs):
            captured.update(kwargs)
            return '{"login":{"path":"/login","method":"POST"}}'

        executor = ApiCaseExecutor(
            agent_config=PiConfig(), stage_runner=runner, attachment_downloader=Downloader()
        )
        executor.execute(task, datetime.fromisoformat("2026-06-23T10:00:00+08:00"), lambda _: None)
        self.assertEqual(captured["media"], ["/tmp/example.png"])
        self.assertIn("参考截图", captured["extra_instruction"])
