import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from testing_agent_ai_worker.config.models import PiConfig
from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.models.execution import TaskStatus
from testing_agent_ai_worker.models.task import (
    RepositoryBinding,
    Task,
    TaskPayload,
)
from testing_agent_ai_worker.platform.skills import SkillPreparer
from testing_agent_ai_worker.tasks.git_workspace import task_run_root
from testing_agent_ai_worker.tasks.ui_case_generate import chain, surface
from testing_agent_ai_worker.tasks.ui_case_generate.executor import UiCaseExecutor
from testing_agent_ai_worker.tasks.ui_case_generate.repository_source import (
    RepositorySource,
    RepositorySourceError,
)
from testing_agent_ai_worker.worker.dispatcher import WorkerTaskDispatcherExecutor
from tests.support.git import credentials
from tests.unit.tasks.ui_case_generate.test_executor import VALID_YAML

COMMIT = "a" * 40
TOKEN = "secret-token-1"
FIXTURES = Path(__file__).resolve().parents[3] / "fixtures/ui_generation"


def _binding() -> RepositoryBinding:
    return RepositoryBinding.model_validate(
        {
            "bindingId": "binding-1",
            "repositoryId": "repo-1",
            "instanceUrl": "https://gitlab.example.com",
            "pathWithNamespace": "team/web-admin",
            "cloneUrl": "https://gitlab.example.com/team/web-admin.git",
            "branch": "main",
            "headCommit": COMMIT,
            "connectionId": "conn-1",
        }
    )


def _task(*, metadata: dict | None = None) -> Task:
    payload_metadata = {
        "sourceKind": "repository",
        "sourceRepository": {
            "bindingId": "binding-1",
            "repositoryId": "repo-1",
            "pathWithNamespace": "team/web-admin",
            "branch": "main",
            "commit": COMMIT,
            "commitMode": "profile",
        },
        "sourceCommit": COMMIT,
        "uiWorkflowVersion": "ui_three_stage/1.0",
        "functionalCases": json.loads((FIXTURES / "cases.json").read_text()),
    }
    payload_metadata.update(metadata or {})
    return Task(
        task_id="ui-task-1",
        attempt_id="run-1",
        generate_task_id="generate-1",
        task_type="ui_case_generate",
        project_id="project-1",
        sprint_id="sprint-1",
        requirement_id="requirement-1",
        checkpoint_enabled=True,
        current_stage="ui_surface",
        config_json="{}",
        bindings=[_binding()],
        payload=TaskPayload(metadata=payload_metadata),
    )


class _RecordingPreparer:
    def __init__(self, run_root: Path, *, error: str = "") -> None:
        self.run_root = run_root
        self.error = error
        self.calls: list[dict] = []

    def prepare(self, *, task: Task, credentials) -> RepositorySource:
        self.calls.append({"task": task, "credentials": credentials})
        self.run_root.mkdir(parents=True, exist_ok=True)
        if self.error:
            raise RepositorySourceError(self.error)
        source_root = self.run_root / "source"
        source_root.mkdir(parents=True, exist_ok=True)
        (source_root / "page.vue").write_text("<div>登录</div>", encoding="utf-8")
        return RepositorySource(
            binding=task.bindings[0],
            run_root=self.run_root,
            source_root=source_root,
            commit=COMMIT,
        )


class UiCaseSourceDispatchTests(unittest.TestCase):
    def test_invalid_ui_snapshots_fail_before_skill_download_or_source_preparation(self) -> None:
        root = self.enterContext(tempfile.TemporaryDirectory())
        config = PiConfig(runtime_root=root)
        client, preparer, fetch_credentials, runner = Mock(), Mock(), Mock(), Mock()
        executor = UiCaseExecutor(
            agent_config=config,
            repository_source_preparer=preparer,
            credentials_fetcher=fetch_credentials,
            skill_runner=runner,
        )
        dispatcher = WorkerTaskDispatcherExecutor(
            api_executor=Mock(),
            functional_executor=Mock(),
            requirement_executor=Mock(),
            ui_executor=executor,
            skill_preparer=SkillPreparer(client, config, "worker"),
        )
        for version, checkpoint, stage, error in (
            (None, True, "ui_surface", "不支持的 UI 工作流版本"),
            ("ui_three_stage/2.0", True, "ui_surface", "不支持的 UI 工作流版本"),
            ("ui_three_stage/1.0", False, "ui_surface", "有效阶段及人工审核"),
            ("ui_three_stage/1.0", True, "", "有效阶段及人工审核"),
            ("ui_three_stage/1.0", True, "generate", "有效阶段及人工审核"),
        ):
            with self.subTest(version=version, checkpoint=checkpoint, stage=stage):
                task = _task(metadata={"uiSurfaceMaterial": {"candidateId": "material-1"}})
                if version is None:
                    del task.payload.metadata["uiWorkflowVersion"]
                else:
                    task.payload.metadata["uiWorkflowVersion"] = version
                task.checkpoint_enabled = checkpoint
                task.current_stage = stage
                started_at = datetime.now().astimezone()
                with self.assertRaisesRegex(UserFacingError, error):
                    dispatcher.execute(task, started_at, Mock())
                result = executor.execute(task, started_at, Mock())
                self.assertEqual(result.status, TaskStatus.FAILED)
                self.assertIn(error, result.error_message or "")

        self.assertEqual(client.mock_calls, [])
        self.assertEqual(preparer.mock_calls, [])
        fetch_credentials.assert_not_called()
        runner.assert_not_called()
        self.assertFalse(task_run_root(config, task).exists())

    def test_repository_source_failure_retains_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            agent_config = PiConfig(runtime_root=root)
            task = _task()
            run_root = task_run_root(agent_config, task)
            executor = UiCaseExecutor(
                agent_config=agent_config,
                repository_source_preparer=_RecordingPreparer(run_root, error="仓库 clone 失败"),
                credentials_fetcher=Mock(return_value=credentials()),
                skill_runner=lambda **kwargs: VALID_YAML,
            )

            result = executor.execute(task, datetime.now().astimezone(), lambda _: None)

            self.assertEqual(TaskStatus.FAILED, result.status)
            self.assertIn("仓库 clone 失败", result.error_message or "")
            self.assertTrue(run_root.is_dir())
            self.assertTrue((run_root / ".retain-until").is_file())
            self.assertFalse((run_root / ".active").exists())

    def test_repository_source_without_credentials_fails_before_clone(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            task = _task()
            preparer = Mock()
            executor = UiCaseExecutor(
                agent_config=PiConfig(runtime_root=root),
                repository_source_preparer=preparer,
                credentials_fetcher=Mock(return_value=[]),
                skill_runner=lambda **kwargs: VALID_YAML,
            )

            result = executor.execute(task, datetime.now().astimezone(), lambda _: None)

            self.assertEqual(TaskStatus.FAILED, result.status)
            self.assertIn("GitLab 凭据不可用", result.error_message or "")
            preparer.prepare.assert_not_called()

    def test_material_surface_runs_source_extraction_and_dom_verification(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            agent_config = PiConfig(runtime_root=root)
            task = _task(
                metadata={
                    "uiSurfaceMaterial": {"candidateId": "material-1", "content": {}},
                }
            )
            run_root = task_run_root(agent_config, task)
            executor = UiCaseExecutor(
                agent_config=agent_config,
                repository_source_preparer=_RecordingPreparer(run_root),
                credentials_fetcher=Mock(return_value=credentials()),
                client=Mock(),
            )

            with (
                patch.object(surface, "execute_surface") as execute_surface,
                patch.object(chain, "execute_stage") as execute_stage,
            ):
                result = executor.execute(task, datetime.now().astimezone(), lambda _: None)

            self.assertIsNone(result)
            execute_surface.assert_called_once()
            execute_stage.assert_not_called()

    def test_three_stage_repository_surface_reports_source_identity(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            agent_config = PiConfig(runtime_root=root)
            task = _task()
            run_root = task_run_root(agent_config, task)
            surface = json.loads((FIXTURES / "surface.json").read_text())
            progress = []
            executor = UiCaseExecutor(
                agent_config=agent_config,
                repository_source_preparer=_RecordingPreparer(run_root),
                credentials_fetcher=Mock(return_value=credentials()),
                skill_runner=lambda **kwargs: json.dumps(surface, ensure_ascii=False),
            )

            result = executor.execute(task, datetime.now().astimezone(), progress.append)

            self.assertIsNone(result)
            self.assertFalse(run_root.exists())

        self.assertEqual("waiting_review", progress[-1].stage_status)
        intermediate = json.loads(progress[-1].intermediate_json_text)
        self.assertEqual("repo-1", intermediate["sourceRepository"]["repositoryId"])
        self.assertEqual(COMMIT, intermediate["sourceCommit"])
        self.assertEqual(surface, intermediate["uiSurface"])
        self.assertNotIn(TOKEN, progress[-1].intermediate_json_text)


if __name__ == "__main__":
    unittest.main()
