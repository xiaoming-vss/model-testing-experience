import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from testing_agent_ai_worker.agent.paths import resolve_task_workspace
from testing_agent_ai_worker.config.models import PiConfig
from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.models.execution import (
    TaskProgress,
    TaskReporter,
    TaskResult,
    TaskStatus,
)
from testing_agent_ai_worker.models.task import LlmCredentials, Task, TaskPayload
from testing_agent_ai_worker.tasks.functional_case_generate import executor as executor_module
from testing_agent_ai_worker.tasks.functional_case_generate.executor import FunctionalCaseExecutor
from testing_agent_ai_worker.tasks.functional_case_generate.validation import context
from testing_agent_ai_worker.tasks.retention import cleanup_delivered_batch
from tests.unit.tasks.functional_case_generate.fixtures import analysis, material

from .fixtures import verified_review


class FunctionalCaseExecutorTests(unittest.TestCase):
    def _make_task(
        self,
        *,
        source_type: str = "requirement",
        document_type: str = "",
        source_format: str = "requirement_understanding_json",
        source_format_version: str = "0.2",
        source_content: str | None = None,
        checkpoint_enabled: bool = True,
        current_stage: str = "requirement_analysis",
        config_json: str = "",
    ) -> Task:
        return Task(
            task_id="task-functional-1",
            attempt_id="run-functional-1",
            generate_task_id="generate-functional-1",
            task_type="functional_case_generate",
            project_id="project-1",
            sprint_id="sprint-1",
            requirement_id="requirement-1",
            checkpoint_enabled=checkpoint_enabled,
            current_stage=current_stage,
            config_json=config_json,
            payload=TaskPayload(
                source_content=(
                    source_content
                    if source_content is not None
                    else json.dumps(material(), ensure_ascii=False)
                ),
                source_type=source_type,
                document_type=document_type,
                source_format=source_format,
                source_format_version=source_format_version,
                extra_instruction="优先覆盖核心业务链路和异常场景",
            ),
        )

    def test_execute_fails_before_stage_when_source_format_is_missing(self) -> None:
        task = self._make_task(source_format="", source_format_version="")
        runner = AsyncMock()
        executor = FunctionalCaseExecutor(agent_config=PiConfig(), skill_runner=runner)

        result = executor.execute(
            task,
            datetime.fromisoformat("2026-06-23T10:00:00+08:00"),
            lambda progress: None,
        )

        self.assertEqual(result.status, TaskStatus.FAILED)
        runner.assert_not_called()
        self.assertIn("source_format", result.error_message or "")

    def test_execute_fails_before_stage_when_source_format_is_unsupported(self) -> None:
        task = self._make_task(source_format="requirement_understanding_markdown")
        runner = AsyncMock()
        executor = FunctionalCaseExecutor(agent_config=PiConfig(), skill_runner=runner)

        result = executor.execute(
            task,
            datetime.fromisoformat("2026-06-23T10:00:00+08:00"),
            lambda progress: None,
        )

        self.assertEqual(result.status, TaskStatus.FAILED)
        runner.assert_not_called()
        self.assertIn("requirement_understanding_markdown", result.error_message or "")

    def test_execute_fails_before_stage_when_source_format_version_is_unsupported(self) -> None:
        task = self._make_task(source_format_version="1.0")
        runner = AsyncMock()
        executor = FunctionalCaseExecutor(agent_config=PiConfig(), skill_runner=runner)

        result = executor.execute(
            task,
            datetime.fromisoformat("2026-06-23T10:00:00+08:00"),
            lambda progress: None,
        )

        self.assertEqual(result.status, TaskStatus.FAILED)
        runner.assert_not_called()
        self.assertIn("source_format_version", result.error_message or "")

    def test_execute_accepts_requirement_understanding_json_and_uses_source_content(self) -> None:
        runtime = self.enterContext(tempfile.TemporaryDirectory())
        task = self._make_task()
        runner = AsyncMock(return_value=json.dumps(analysis()))
        executor = FunctionalCaseExecutor(
            agent_config=PiConfig(runtime_root=runtime), skill_runner=runner
        )
        progress_events = []

        result = executor.execute(task, datetime.now().astimezone(), progress_events.append)

        self.assertIsNone(result)
        runner.assert_called_once()
        self.assertEqual(runner.call_args.kwargs["input_text"], task.payload.source_content)
        checkpoint = progress_events[-1]
        self.assertEqual(checkpoint.stage_status, "waiting_review")
        summary = json.loads(checkpoint.result_summary_json)
        self.assertEqual(summary["sourceFormat"], "requirement_understanding_json")
        self.assertEqual(summary["sourceFormatVersion"], "0.2")
        self.assertEqual(summary["sourceType"], "requirement")

    def test_execute_rejects_snapshots_without_checkpoint_or_valid_stage(self) -> None:
        runner = AsyncMock()
        executor = FunctionalCaseExecutor(agent_config=PiConfig(), skill_runner=runner)
        for checkpoint, stage in (
            (False, "requirement_analysis"),
            (False, "detailed_cases"),
            (False, "relation_analysis"),
            (True, ""),
            (True, "generate"),
        ):
            with self.subTest(checkpoint=checkpoint, stage=stage):
                task = self._make_task(
                    checkpoint_enabled=checkpoint,
                    current_stage=stage,
                    config_json='{"revisionInstruction": "更新预期"}',
                )
                with self.assertRaisesRegex(UserFacingError, "有效阶段及人工审核"):
                    executor.execute(task, datetime.now().astimezone(), Mock())

        runner.assert_not_called()

    def test_execute_fails_before_stage_when_source_content_is_not_json(self) -> None:
        task = self._make_task(source_content="登录后可以新增、编辑、删除项目")
        runner = AsyncMock()
        executor = FunctionalCaseExecutor(agent_config=PiConfig(), skill_runner=runner)

        result = executor.execute(
            task,
            datetime.fromisoformat("2026-06-23T10:00:00+08:00"),
            lambda progress: None,
        )

        self.assertEqual(result.status, TaskStatus.FAILED)
        runner.assert_not_called()
        self.assertIn("不是合法 JSON", result.error_message or "")

    def test_execute_fails_before_stage_when_source_content_is_not_requirement_material(
        self,
    ) -> None:
        task = self._make_task(source_content=json.dumps({"artifactType": "other"}))
        runner = AsyncMock()
        executor = FunctionalCaseExecutor(agent_config=PiConfig(), skill_runner=runner)

        result = executor.execute(
            task,
            datetime.fromisoformat("2026-06-23T10:00:00+08:00"),
            lambda progress: None,
        )

        self.assertEqual(result.status, TaskStatus.FAILED)
        runner.assert_not_called()
        self.assertIn("artifactType", result.error_message or "")

    def test_execute_checkpoint_requirement_analysis_ignores_legacy_enhanced_text_and_returns_none(
        self,
    ) -> None:
        progress_events: list[TaskProgress] = []
        captured: dict[str, object] = {}
        requirement_analysis_json = json.dumps(analysis(), ensure_ascii=False)

        async def fake_skill_runner(**kwargs) -> str:
            captured.update(kwargs)
            return requirement_analysis_json

        task = self._make_task(
            checkpoint_enabled=True,
            current_stage="requirement_analysis",
            config_json=json.dumps(
                {
                    "enhancedText": "这是审核后的增强文本",
                    "requirementAnalysis": None,
                    "caseNames": None,
                },
                ensure_ascii=False,
            ),
        )
        runtime_root = self.enterContext(tempfile.TemporaryDirectory())
        executor = FunctionalCaseExecutor(
            agent_config=PiConfig(
                runtime_root=runtime_root,
            ),
            skill_runner=fake_skill_runner,
        )

        result = executor.execute(
            task,
            datetime.fromisoformat("2026-06-23T10:00:00+08:00"),
            progress_events.append,
        )

        self.assertIsNone(result)
        self.assertEqual(captured["input_text"], task.payload.source_content)
        self.assertEqual(captured["skill_name"], "mtx-analyze-functional-requirements")
        self.assertEqual(captured["extra_instruction"], task.payload.extra_instruction)
        self.assertEqual(captured["session_key"], "run-functional-1")
        self.assertEqual(
            Path(str(captured["config_path"])).parent,
            Path(runtime_root).resolve(),
        )
        self.assertFalse(Path(str(captured["config_path"])).exists())
        self.assertEqual(
            Path(str(captured["workspace"])),
            resolve_task_workspace(executor.agent_config, task),
        )
        self.assertEqual(len(progress_events), 1)
        self.assertEqual(progress_events[0].current_stage, "requirement_analysis")
        self.assertEqual(progress_events[0].stage_status, "waiting_review")
        config = json.loads(progress_events[0].intermediate_json_text)
        self.assertNotIn("enhancedText", config)
        self.assertEqual(config["requirementAnalysis"], analysis())
        self.assertIsNone(config["caseNames"])

    def test_execute_checkpoint_requirement_analysis_ignores_invalid_old_config(self) -> None:
        progress_events: list[TaskProgress] = []
        task = self._make_task(
            checkpoint_enabled=True,
            current_stage="requirement_analysis",
            config_json="not-json",
        )
        executor = FunctionalCaseExecutor(
            agent_config=PiConfig(),
            skill_runner=AsyncMock(return_value=json.dumps(analysis())),
        )

        result = executor.execute(
            task,
            datetime.fromisoformat("2026-06-23T10:00:00+08:00"),
            progress_events.append,
        )

        self.assertIsNone(result)
        self.assertEqual(1, len(progress_events))
        self.assertEqual("waiting_review", progress_events[0].stage_status)

    def test_execute_checkpoint_case_names_uses_saved_requirement_analysis_and_returns_none(
        self,
    ) -> None:
        progress_events: list[TaskProgress] = []
        captured: dict[str, object] = {}
        requirement_analysis = analysis()
        case_names_json = json.dumps(
            {
                "categories": [
                    {
                        "model": "登录",
                        "data": [
                            {
                                "test_model": "功能场景",
                                "test_points": [{"case_name": "验证登录成功"}],
                            }
                        ],
                    }
                ]
            },
            ensure_ascii=False,
        )

        async def fake_skill_runner(**kwargs) -> str:
            captured.update(kwargs)
            return case_names_json

        task = self._make_task(
            checkpoint_enabled=True,
            current_stage="case_names",
            config_json=json.dumps(
                {
                    "requirementAnalysis": requirement_analysis,
                    "caseNames": None,
                },
                ensure_ascii=False,
            ),
        )
        executor = FunctionalCaseExecutor(
            agent_config=PiConfig(),
            skill_runner=fake_skill_runner,
        )

        result = executor.execute(
            task,
            datetime.fromisoformat("2026-06-23T10:00:00+08:00"),
            progress_events.append,
        )

        self.assertIsNone(result)
        self.assertEqual(captured["skill_name"], "mtx-generate-traceable-test-points")
        self.assertEqual(task.payload.extra_instruction, captured["extra_instruction"])
        self.assertIn(task.payload.source_content, captured["input_text"])
        self.assertIn(json.dumps(requirement_analysis, ensure_ascii=False), captured["input_text"])
        self.assertEqual(len(progress_events), 1)
        self.assertEqual(progress_events[0].current_stage, "case_names")
        self.assertEqual(progress_events[0].stage_status, "waiting_review")
        config = json.loads(progress_events[0].intermediate_json_text)
        self.assertIsNotNone(config["requirementAnalysis"])
        self.assertIsNotNone(config["caseNames"])

    def test_execute_checkpoint_detailed_cases_resumes_from_config_and_returns_success(
        self,
    ) -> None:
        progress_events: list[TaskProgress] = []
        captured: dict[str, object] = {}
        requirement_analysis = analysis()
        case_names = {
            "categories": [
                {
                    "model": "登录",
                    "data": [
                        {
                            "test_model": "功能场景",
                            "test_points": [{"case_name": "验证登录成功"}],
                        }
                    ],
                },
                {
                    "model": "项目管理",
                    "data": [
                        {
                            "test_model": "功能场景",
                            "test_points": [{"case_name": "验证项目新增成功"}],
                        }
                    ],
                },
            ]
        }
        final_batch_json = json.dumps(
            {
                "cases": [
                    {
                        "case_module": "登录",
                        "case_title": "验证登录成功",
                        "case_type": "功能测试",
                        "priority": "1",
                        "precondition": ["1. 用户已进入登录页"],
                        "test_steps": ["1. 输入正确账号密码并登录"],
                        "expected_results": ["1. 登录成功并跳转到首页"],
                    },
                    {
                        "case_module": "项目管理",
                        "case_title": "验证项目新增成功",
                        "case_type": "功能测试",
                        "priority": "1",
                        "precondition": ["1. 用户已成功登录"],
                        "test_steps": ["1. 新增项目并提交"],
                        "expected_results": ["1. 项目新增成功并展示在列表中"],
                    },
                ]
            },
            ensure_ascii=False,
        )

        async def fake_detailed_batch_runner(**kwargs) -> str:
            captured.update(kwargs)
            return final_batch_json

        task = self._make_task(
            checkpoint_enabled=True,
            current_stage="detailed_cases",
            config_json=json.dumps(
                {
                    "requirementAnalysis": requirement_analysis,
                    "caseNames": case_names,
                },
                ensure_ascii=False,
            ),
        )
        executor = FunctionalCaseExecutor(
            agent_config=PiConfig(),
            detailed_batch_runner=fake_detailed_batch_runner,
        )

        result = executor.execute(
            task,
            datetime.fromisoformat("2026-06-23T10:00:00+08:00"),
            progress_events.append,
        )

        self.assertEqual(captured["skill_name"], "mtx-generate-solution-test-cases")
        self.assertEqual(captured["source_text"], task.payload.source_content)
        self.assertEqual(
            captured["requirement_analysis_json"],
            json.dumps(requirement_analysis, ensure_ascii=False),
        )
        self.assertEqual(captured["case_names_json"], json.dumps(case_names, ensure_ascii=False))
        self.assertNotIn("on_progress", captured)
        self.assertEqual(progress_events, [])
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(result.output_yaml, final_batch_json)
        final_config = json.loads(result.intermediate_json_text)
        self.assertNotIn("enhancedText", final_config)
        self.assertEqual(len(final_config["caseNames"]["categories"]), 2)

    def test_execute_uses_task_scoped_agent_config_when_llm_credentials_exist(self) -> None:
        task = self._make_task()
        task.payload.llm_credentials = LlmCredentials(
            model="gpt-5.4-mini",
            api_key="platform-key",
            base_url="https://example.test/v1",
        )
        captured = []

        async def fake_skill_runner(**kwargs):
            config_path = Path(kwargs["config_path"])
            captured.append(config_path)
            generated_config = json.loads(config_path.read_text(encoding="utf-8"))
            self.assertEqual(generated_config["model"], "gpt-5.4-mini")
            self.assertEqual(generated_config["api_key"], "platform-key")
            self.assertEqual(generated_config["base_url"], "https://example.test/v1")
            return json.dumps(analysis())

        with tempfile.TemporaryDirectory() as temp_dir:
            executor = FunctionalCaseExecutor(
                agent_config=PiConfig(runtime_root=temp_dir),
                skill_runner=fake_skill_runner,
            )
            result = executor.execute(task, datetime.now().astimezone(), lambda _: None)

        self.assertIsNone(result)
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0].parent, Path(temp_dir))
        self.assertFalse(captured[0].exists())

    def test_batch_disposal_waits_for_final_delivery_and_preserves_failed_attempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            executor = FunctionalCaseExecutor(agent_config=PiConfig(runtime_root=tmp))
            task = self._make_task(current_stage="detailed_cases")
            reporter = TaskReporter(Mock(), Mock())
            now = datetime.now().astimezone()
            result = TaskResult(
                task_id=task.task_id, status=TaskStatus.SUCCESS, started_at=now, finished_at=now
            )

            def interrupt(**_kwargs):
                context.get().checkpoint.write("part", "saved")
                raise TimeoutError

            def resume(**_kwargs):
                self.assertEqual(context.get().checkpoint.read("part"), "saved")
                return result

            with (
                patch.object(executor_module, "execute_checkpoint_task", side_effect=interrupt),
                self.assertRaises(TimeoutError),
            ):
                executor.execute(task, now, reporter)
            root = resolve_task_workspace(executor.agent_config, task) / "functional-batches"
            with patch.object(executor_module, "execute_checkpoint_task", side_effect=resume):
                executor.execute(task, now, reporter)
            self.assertTrue(root.exists())
            cleanup_delivered_batch(result._completed_batch)
            self.assertFalse(root.exists())
            task.current_stage = "case_names"
            with patch.object(executor_module, "execute_checkpoint_task", return_value=None):
                executor.execute(task, now, reporter)
            self.assertFalse(root.exists())

    def test_review_timeout_preserves_cases_and_resume_never_calls_writer(self):
        import asyncio

        from testing_agent_ai_worker.core.errors import AgentOutputError
        from testing_agent_ai_worker.tasks.functional_case_generate.detailed_batches import (
            run_functional_detailed_case_batches,
        )

        from .fixtures import case, traceable_modules

        cfg = {
            "caseNames": traceable_modules("A", "B", "C", "D", "E"),
            "requirementAnalysis": analysis(),
            "historyCasePlanning": {"currentCases": []},
        }
        calls = []
        reviewing = False
        running = 0
        peak = 0
        ready = asyncio.Event()

        async def run(prompt, *, session_key):
            nonlocal running, peak
            if ":module:" in session_key:
                self.assertFalse(reviewing)
                running += 1
                peak = max(running, peak)
                if running == 4:
                    ready.set()
                await asyncio.wait_for(ready.wait(), 2)
                running -= 1
                goals = json.JSONDecoder().raw_decode(prompt.split("【本批生成目标】\n")[1])[0]
                calls.extend(t["id"] for t in goals)
                return json.dumps(
                    {
                        "cases": [
                            dict(
                                case(t["title"], t["module"]),
                                generationTargetId=t["id"],
                                assertionSteps={t["id"] + ".a1": 1},
                            )
                            for t in goals
                        ]
                    }
                )
            self.assertIn("独立审核测试规则", prompt)
            if not reviewing:
                raise AgentOutputError("超时", reason="request_timeout")
            return verified_review(prompt)

        def factory(**kwargs):
            agent = AsyncMock()
            agent.__aenter__.return_value = agent
            agent.run.side_effect = run
            return agent

        async def batch(**kwargs):
            return await run_functional_detailed_case_batches(**kwargs, from_config=factory)

        def task():
            return self._make_task(current_stage="detailed_cases", config_json=json.dumps(cfg))

        sleep = asyncio.sleep
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(asyncio, "sleep", new=lambda n: sleep(n if n < 1 else 0)),
        ):
            executor = FunctionalCaseExecutor(
                agent_config=PiConfig(runtime_root=tmp), detailed_batch_runner=batch
            )
            root = resolve_task_workspace(PiConfig(runtime_root=tmp), task())
            skill = root / "skills" / "mtx-review-functional-test-cases" / "SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("独立审核测试规则", encoding="utf-8")
            progress = []
            result = executor.execute(task(), datetime.now().astimezone(), progress.append)
            self.assertEqual(result.status, TaskStatus.FAILED)
            self.assertEqual(json.loads(result.result_summary_json), {"reviewDraft": True})
            self.assertEqual(peak, 4)
            self.assertCountEqual(calls, ["P1", "P2", "P3", "P4", "P5"])
            saved = cfg["reviewDraft"] = json.loads(result.output_yaml)
            reviewing = True
            next_task = task().model_copy(update={"attempt_id": "resume-1"})
            done = executor.execute(next_task, datetime.now().astimezone(), progress.append)
            self.assertEqual(done.status, TaskStatus.SUCCESS)
            self.assertEqual(
                [c["case_id"] for c in saved["cases"]],
                [c["case_id"] for c in json.loads(done.output_yaml)["cases"]],
            )


if __name__ == "__main__":
    unittest.main()
