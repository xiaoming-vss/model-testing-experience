import json
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime
from functools import partial
from pathlib import Path

from testing_agent_ai_worker.agent.paths import resolve_task_workspace
from testing_agent_ai_worker.config.models import PiConfig
from testing_agent_ai_worker.models.execution import TaskProgress, TaskStatus
from testing_agent_ai_worker.models.task import LlmCredentials, Task, TaskPayload
from testing_agent_ai_worker.tasks.api_case_generate.chain import ChainRunResult, run_api_stage
from testing_agent_ai_worker.tasks.api_case_generate.design_contract import (
    DESIGN_SCHEMA_VERSION,
    DesignValidationError,
    validate_design_object,
)
from testing_agent_ai_worker.tasks.api_case_generate.executor import ApiCaseExecutor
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
            openapi_content='{"openapi":"3.0.0"}',
            source_content='{"openapi":"3.0.0"}',
            source_type="openapi",
            target_scope="只处理登录与鉴权接口",
            extra_instruction="帮我生成登录、项目增删改查的用例",
        ),
    )


class ApiCaseExecutorTests(unittest.TestCase):
    def test_execute_runs_chain_submits_progress_and_returns_success_result(self) -> None:
        task = make_api_case_task()
        progress_events: list[TaskProgress] = []
        captured: dict[str, object] = {}
        events: list[str] = []

        def fake_chain_runner(
            **kwargs,
        ) -> ChainRunResult:
            events.append("chain")
            captured.update(kwargs)
            callback = kwargs["on_extractor_result"]
            callback('{"login":{"path":"/login","method":"POST"}}')
            return ChainRunResult(
                extractor_output='{"login":{"path":"/login","method":"POST"}}',
                generator_output="cases:\n  - {name: login, orderNo: 1, method: POST, urlTemplate: /login}",
            )

        runtime_root = self.enterContext(tempfile.TemporaryDirectory())
        executor = ApiCaseExecutor(
            agent_config=PiConfig(
                runtime_root=runtime_root,
            ),
            chain_runner=fake_chain_runner,
        )

        result = executor.execute(
            task,
            datetime.fromisoformat("2026-06-23T10:00:00+08:00"),
            progress_events.append,
        )

        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(
            result.intermediate_json_text, '{"login":{"path":"/login","method":"POST"}}'
        )
        self.assertEqual(
            result.output_yaml,
            "cases:\n  - {name: login, orderNo: 1, method: POST, urlTemplate: /login}",
        )
        self.assertEqual(len(progress_events), 1)
        self.assertEqual(progress_events[0].task_id, "task-1")
        self.assertEqual(
            progress_events[0].intermediate_json_text, '{"login":{"path":"/login","method":"POST"}}'
        )
        self.assertEqual(progress_events[0].current_stage, "interface_extract")
        self.assertEqual(progress_events[0].stage_status, "running")
        self.assertEqual(captured["session_key"], "run-1")
        self.assertEqual(
            Path(str(captured["workspace"])),
            resolve_task_workspace(executor.agent_config, task),
        )
        self.assertEqual(events, ["chain"])
        self.assertEqual(
            Path(str(captured["config_path"])).parent,
            Path(runtime_root).resolve(),
        )
        self.assertFalse(Path(str(captured["config_path"])).exists())
        self.assertEqual(captured["extractor_skill_name"], "mtx-extract-interface-test-config")
        self.assertEqual(captured["generator_skill_name"], "mtx-generate-api-test-case")
        self.assertIn("只处理登录与鉴权接口", captured["extra_instruction"])
        self.assertIn("帮我生成登录、项目增删改查的用例", captured["extra_instruction"])

        summary = json.loads(result.result_summary_json)
        self.assertEqual(summary["status"], "success")
        self.assertEqual(summary["taskType"], "api_case_generate")

    def test_execute_returns_failed_result_for_unsupported_task_type(self) -> None:
        task = make_api_case_task(task_type="functional_case_generate")
        executor = ApiCaseExecutor(
            agent_config=PiConfig(),
            chain_runner=lambda **kwargs: ChainRunResult("", ""),
        )

        result = executor.execute(
            task,
            datetime.fromisoformat("2026-06-23T10:00:00+08:00"),
            lambda progress: None,
        )

        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertIn("functional_case_generate", result.error_message or "")

    def test_execute_uses_task_scoped_agent_config_when_llm_credentials_exist(self) -> None:
        task = make_api_case_task()
        task.payload.llm_credentials = LlmCredentials(
            model="gpt-5.4-mini",
            api_key="platform-key",
            base_url="https://example.test/v1",
        )
        captured: dict[str, object] = {}

        with tempfile.TemporaryDirectory() as temp_dir:
            base_config_path = Path(temp_dir) / "pi.json"
            base_config_path.write_text(
                json.dumps(
                    {
                        "agents": {"defaults": {"provider": "auto", "model": "gpt-4.1"}},
                        "providers": {"custom": {"apiKey": None, "apiBase": None}},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            def fake_chain_runner(**kwargs) -> ChainRunResult:
                captured.update(kwargs)
                generated_config = json.loads(
                    Path(str(kwargs["config_path"])).read_text(encoding="utf-8")
                )
                self.assertEqual(generated_config["model"], "gpt-5.4-mini")
                self.assertEqual(generated_config["api_key"], "platform-key")
                self.assertEqual(
                    generated_config["base_url"],
                    "https://example.test/v1",
                )
                return ChainRunResult(
                    extractor_output='{"login":{"path":"/login","method":"POST"}}',
                    generator_output="cases:\n  - {name: login, orderNo: 1, method: POST, urlTemplate: /login}",
                )

            executor = ApiCaseExecutor(
                agent_config=PiConfig(
                    runtime_root=str(Path(temp_dir) / "runtime-root"),
                ),
                chain_runner=fake_chain_runner,
            )

            result = executor.execute(
                task,
                datetime.fromisoformat("2026-06-23T10:00:00+08:00"),
                lambda progress: None,
            )

        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertNotEqual(captured["config_path"], str(base_config_path))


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

        def stage_runner(**kwargs):
            calls.append(kwargs)
            return outputs[len(calls) - 1]

        executor = ApiCaseExecutor(agent_config=PiConfig(), stage_runner=stage_runner)
        events = []
        start = datetime.fromisoformat("2026-06-23T10:00:00+08:00")
        self.assertIsNone(executor.execute(task, start, events.append))
        self.assertEqual(events[-1].stage_status, "waiting_review")
        self.assertEqual(calls[0]["stage"], "interface_extract")
        extracted_config = json.loads(events[-1].intermediate_json_text)
        self.assertIn("apiExtraction", extracted_config)
        self.assertNotIn("apiDesign", extracted_config)

        task.current_stage = "api_design"
        task.config_json = events[-1].intermediate_json_text
        self.assertIsNone(executor.execute(task, start, events.append))
        self.assertEqual(events[-1].stage_status, "waiting_review")
        self.assertEqual(calls[1]["stage"], "api_design")
        design_config = json.loads(events[-1].intermediate_json_text)
        self.assertIn("apiExtraction", design_config)
        self.assertIn("apiDesign", design_config)
        self.assertIn("read_one", calls[1]["input_text"])

        task.current_stage = "generate"
        task.config_json = events[-1].intermediate_json_text
        result = executor.execute(task, start, events.append)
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

        def runner(**kwargs):
            captured.update(kwargs)
            return '{"login":{"path":"/login","method":"POST"}}'

        executor = ApiCaseExecutor(
            agent_config=PiConfig(), stage_runner=runner, attachment_downloader=Downloader()
        )
        executor.execute(task, datetime.fromisoformat("2026-06-23T10:00:00+08:00"), lambda _: None)
        self.assertEqual(captured["media"], ["/tmp/example.png"])
        self.assertIn("参考截图", captured["extra_instruction"])
