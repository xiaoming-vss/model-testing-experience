import unittest
from typing import Any
from unittest.mock import patch

from testing_agent_ai_worker.models.task import Task, TaskPayload
from testing_agent_ai_worker.platform.errors import TaskSourceError
from testing_agent_ai_worker.platform.task_source import HttpClaimTaskSource
from testing_agent_ai_worker.worker.poller import TaskPoller


class FakePlatformHttpClient:
    def __init__(self) -> None:
        self.timeout_seconds = 5.0
        self.claim_called = False
        self.snapshot_called = False
        self.credentials_called = False
        self.raise_on_credentials = False

    def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any] | None:
        self.claim_called = True
        self.last_claim_path = path
        self.last_claim_body = json_body
        return {
            "taskId": "worker-task-1",
            "attemptId": "run-1",
            "generateTaskId": "generate-task-1",
            "taskType": "api_case_generate",
            "projectId": "project-1",
            "sprintId": "sprint-1",
            "requirementId": "req-1",
            "leaseSeconds": 30,
            "llmConnectionId": "conn-1",
        }

    def get(self, path: str, **_kwargs: Any) -> dict[str, Any] | None:
        if "credentials" in path:
            return self.credentials(path)
        return self.snapshot(path)

    def snapshot(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        self.snapshot_called = True
        self.last_snapshot_path = path
        return {
            "taskType": "api_case_generate",
            "run": {
                "taskId": "worker-task-1",
                "attemptId": "run-1",
                "generateTaskId": "generate-task-1",
                "taskType": "api_case_generate",
                "name": "OpenAPI 用例生成",
                "projectId": "project-1",
                "sprintId": "sprint-1",
                "requirementId": "req-1",
                "sourceType": "openapi",
                "sourceContent": '{"openapi":"3.0.0"}',
                "targetScope": "只处理登录与鉴权接口",
                "instruction": "只提取登录接口",
                "checkpointEnabled": False,
                "currentStage": "ignored_stage",
                "configJson": '{"ignored":true}',
            },
            "checkpointEnabled": True,
            "currentStage": "case_names",
            "configJson": '{"enhancedText":"审核后文本"}',
        }

    def credentials(
        self,
        path: str,
        max_retries: int = 3,
        backoff_base: float = 1.0,
    ) -> Any:
        if self.raise_on_credentials:
            raise TaskSourceError("凭证接口不可用")
        self.credentials_called = True
        self.last_credentials_path = path
        return {
            "baseUrl": "https://test-llm.example.com/v1",
            "modelId": "gpt-4o",
            "apiKey": "sk-test",
        }


class TaskSourceTests(unittest.TestCase):
    def test_auxiliary_tasks_consume_current_material_from_control_plane(self) -> None:
        for kind in ("repository_profile", "code_risk_analysis"):
            with self.subTest(kind=kind):

                class AuxiliaryClient(FakePlatformHttpClient):
                    def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any] | None:
                        payload = super().post(path, json_body)
                        assert payload is not None
                        payload["taskType"] = kind
                        return payload

                    def snapshot(
                        self, path: str, params: dict[str, Any] | None = None
                    ) -> dict[str, Any] | None:
                        return {
                            "taskType": kind,
                            "run": {
                                "taskId": "worker-task-1",
                                "attemptId": "run-1",
                                "taskType": kind,
                                "requirement": {
                                    "requirementId": "req-1",
                                    "documentContent": '{"title":"current material"}',
                                },
                                "requirementMaterialCurrent": {
                                    "candidateId": "candidate-a",
                                    "snapshotId": "snapshot-a",
                                },
                            },
                        }

                task = HttpClaimTaskSource(
                    client=AuxiliaryClient(),
                    claim_path="/claim",
                    snapshot_path_template="/snapshot/{task_id}",
                    llm_credentials_path_template="/credentials/{task_id}",
                    worker_id="worker-local",
                ).poll_task()
                self.assertIsNotNone(task)
                assert task is not None and task.requirement_input is not None
                self.assertEqual(task.task_type, kind)
                self.assertEqual(
                    task.requirement_input.document_content, '{"title":"current material"}'
                )

    def test_task_session_key_uses_run_id_directly(self) -> None:
        payload = TaskPayload()

        self.assertEqual(
            Task(
                task_id="task-1",
                attempt_id="run-1",
                task_type="api_case_generate",
                payload=payload,
            ).session_key,
            "run-1",
        )
        self.assertEqual("", payload.source_type)

    def test_poll_task_returns_none_when_claim_returns_empty(self) -> None:
        class EmptyClaimClient(FakePlatformHttpClient):
            def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any] | None:
                self.claim_called = True
                return None

        task_source = HttpClaimTaskSource(
            client=EmptyClaimClient(),
            claim_path="/internal/ai-worker/tasks/claim",
            snapshot_path_template="/internal/ai-worker/tasks/{task_id}/snapshot",
            llm_credentials_path_template="/internal/ai-worker/tasks/{task_id}/llm-credentials",
            worker_id="worker-local",
        )

        task = task_source.poll_task()

        self.assertIsNone(task)

    def test_poll_task_rejects_empty_attempt_identity(self) -> None:
        class EmptyAttemptClient(FakePlatformHttpClient):
            def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any] | None:
                payload = super().post(path, json_body)
                assert payload is not None
                payload["attemptId"] = ""
                return payload

        client = EmptyAttemptClient()
        task_source = HttpClaimTaskSource(
            client=client,
            claim_path="/internal/ai-worker/tasks/claim",
            snapshot_path_template="/internal/ai-worker/tasks/{task_id}/snapshot",
            llm_credentials_path_template="/internal/ai-worker/tasks/{task_id}/llm-credentials",
            worker_id="worker-local",
        )

        with self.assertRaises(TaskSourceError):
            task_source.poll_task()
        self.assertFalse(client.snapshot_called)

    def test_poll_task_maps_platform_payload_to_domain_task(self) -> None:
        client = FakePlatformHttpClient()
        task_source = HttpClaimTaskSource(
            client=client,
            claim_path="/internal/ai-worker/tasks/claim",
            snapshot_path_template="/internal/ai-worker/tasks/{task_id}/snapshot",
            llm_credentials_path_template="/internal/ai-worker/tasks/{task_id}/llm-credentials",
            worker_id="worker-local",
        )

        with patch("testing_agent_ai_worker.platform.task_source.time.monotonic", return_value=12):
            task = task_source.poll_task()

        self.assertTrue(client.claim_called)
        self.assertTrue(client.snapshot_called)
        self.assertTrue(client.credentials_called)
        self.assertIsNotNone(task)
        assert task is not None
        self.assertEqual(42, task.lease_deadline_monotonic)
        self.assertNotIn("lease_deadline_monotonic", task.model_dump())
        self.assertEqual("worker-task-1", task.task_id)
        self.assertEqual("run-1", task.attempt_id)
        self.assertEqual("generate-task-1", task.generate_task_id)
        self.assertEqual("api_case_generate", task.task_type)
        self.assertEqual("project-1", task.project_id)
        self.assertEqual("sprint-1", task.sprint_id)
        self.assertEqual("req-1", task.requirement_id)
        self.assertEqual('{"openapi":"3.0.0"}', task.payload.source_content)
        self.assertEqual("openapi", task.payload.source_type)
        self.assertEqual("只处理登录与鉴权接口", task.payload.target_scope)
        self.assertEqual("只提取登录接口", task.payload.extra_instruction)
        self.assertTrue(task.checkpoint_enabled)
        self.assertEqual("case_names", task.current_stage)
        self.assertEqual('{"enhancedText":"审核后文本"}', task.config_json)
        self.assertIsNotNone(task.payload.llm_credentials)
        assert task.payload.llm_credentials is not None
        self.assertEqual("gpt-4o", task.payload.llm_credentials.model)
        self.assertEqual("sk-test", task.payload.llm_credentials.api_key)
        self.assertEqual("https://test-llm.example.com/v1", task.payload.llm_credentials.base_url)
        self.assertIsNone(task.credential_error)

    def test_conflicting_snapshot_rejected_before_reading_credentials(self) -> None:
        for field in ("taskType", "attemptId"):
            with self.subTest(field=field):
                client = FakePlatformHttpClient()
                snapshot = client.snapshot("/snapshot")
                assert snapshot is not None
                target = snapshot if field == "taskType" else snapshot["run"]
                target[field] = "other"
                source = HttpClaimTaskSource(
                    client,
                    "/claim",
                    "/snapshot/{task_id}",
                    "/credentials/{task_id}",
                    "worker-local",
                )
                with patch.object(client, "snapshot", return_value=snapshot):
                    with self.assertRaisesRegex(TaskSourceError, field):
                        source.poll_task()
                self.assertFalse(client.credentials_called)

    def test_older_snapshot_without_attempt_uses_claim_identity(self) -> None:
        client = FakePlatformHttpClient()
        snapshot = client.snapshot("/snapshot")
        assert snapshot is not None
        snapshot["run"].pop("attemptId")
        snapshot["run"]["taskId"] = "generate-task-1"
        source = HttpClaimTaskSource(client, "/claim", "/snapshot/{task_id}", "", "worker-local")
        with patch.object(client, "snapshot", return_value=snapshot):
            task = source.poll_task()
        assert task is not None
        self.assertEqual(task.attempt_id, "run-1")
        self.assertEqual(task.task_id, "worker-task-1")

    def test_poll_task_uses_claim_checkpoint_fields_when_snapshot_omits_them(self) -> None:
        class ClaimCheckpointClient(FakePlatformHttpClient):
            def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any] | None:
                payload = super().post(path, json_body)
                assert payload is not None
                payload["checkpointEnabled"] = True
                payload["currentStage"] = "enhanced_text"
                payload["configJson"] = '{"enhancedText":"来自 claim"}'
                return payload

            def snapshot(
                self, path: str, params: dict[str, Any] | None = None
            ) -> dict[str, Any] | None:
                payload = super().snapshot(path, params)
                assert payload is not None
                payload.pop("checkpointEnabled")
                payload.pop("currentStage")
                payload.pop("configJson")
                return payload

        task_source = HttpClaimTaskSource(
            client=ClaimCheckpointClient(),
            claim_path="/internal/ai-worker/tasks/claim",
            snapshot_path_template="/internal/ai-worker/tasks/{task_id}/snapshot",
            llm_credentials_path_template="/internal/ai-worker/tasks/{task_id}/llm-credentials",
            worker_id="worker-local",
        )

        task = task_source.poll_task()

        self.assertIsNotNone(task)
        assert task is not None
        self.assertTrue(task.checkpoint_enabled)
        self.assertEqual("enhanced_text", task.current_stage)
        self.assertEqual('{"enhancedText":"来自 claim"}', task.config_json)

    def test_poll_task_snapshot_false_overrides_claim_checkpoint_true(self) -> None:
        class SnapshotDisablesCheckpointClient(FakePlatformHttpClient):
            def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any] | None:
                payload = super().post(path, json_body)
                assert payload is not None
                payload["checkpointEnabled"] = True
                payload["currentStage"] = "previous"
                payload["configJson"] = "previous"
                return payload

            def snapshot(
                self, path: str, params: dict[str, Any] | None = None
            ) -> dict[str, Any] | None:
                payload = super().snapshot(path, params)
                assert payload is not None
                payload["checkpointEnabled"] = False
                payload["currentStage"] = ""
                payload["configJson"] = ""
                return payload

        task_source = HttpClaimTaskSource(
            client=SnapshotDisablesCheckpointClient(),
            claim_path="/internal/ai-worker/tasks/claim",
            snapshot_path_template="/internal/ai-worker/tasks/{task_id}/snapshot",
            llm_credentials_path_template="/internal/ai-worker/tasks/{task_id}/llm-credentials",
            worker_id="worker-local",
        )

        task = task_source.poll_task()

        self.assertIsNotNone(task)
        assert task is not None
        self.assertFalse(task.checkpoint_enabled)
        self.assertEqual(task.current_stage, "")
        self.assertEqual(task.config_json, "")

    def test_other_task_credentials_are_never_used(self) -> None:
        client = FakePlatformHttpClient()
        source = HttpClaimTaskSource(
            client, "/claim", "/snapshot/{task_id}", "/credentials/{task_id}", "worker-local"
        )
        credentials = {**client.credentials("/credentials"), "taskId": "other"}
        with patch.object(client, "credentials", return_value=credentials):
            task = source.poll_task()
        assert task is not None
        self.assertIsNone(task.payload.llm_credentials)
        self.assertIn("taskId", task.credential_error or "")

    def test_poll_task_sets_credential_error_on_failure(self) -> None:
        client = FakePlatformHttpClient()
        client.raise_on_credentials = True
        task_source = HttpClaimTaskSource(
            client=client,
            claim_path="/internal/ai-worker/tasks/claim",
            snapshot_path_template="/internal/ai-worker/tasks/{task_id}/snapshot",
            llm_credentials_path_template="/internal/ai-worker/tasks/{task_id}/llm-credentials",
            worker_id="worker-local",
        )

        task = task_source.poll_task()

        self.assertIsNotNone(task)
        assert task is not None
        self.assertEqual("worker-task-1", task.task_id)
        self.assertIsNotNone(task.credential_error)
        self.assertIn("凭证接口不可用", task.credential_error)

    def test_poll_task_does_not_expose_raw_credential_exception_text(self) -> None:
        class SecretCredentialClient(FakePlatformHttpClient):
            def credentials(self, *args: Any, **kwargs: Any) -> Any:
                raise RuntimeError("SECRET-MARKER prompt and token")

        task_source = HttpClaimTaskSource(
            client=SecretCredentialClient(),
            claim_path="/internal/ai-worker/tasks/claim",
            snapshot_path_template="/internal/ai-worker/tasks/{task_id}/snapshot",
            llm_credentials_path_template="/internal/ai-worker/tasks/{task_id}/llm-credentials",
            worker_id="worker-local",
        )

        task = task_source.poll_task()

        assert task is not None
        self.assertNotIn("SECRET-MARKER", task.credential_error or "")
        self.assertIn("RuntimeError", task.credential_error or "")

    def test_claim_validation_error_does_not_expose_input_values(self) -> None:
        class InvalidClaimClient(FakePlatformHttpClient):
            def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any] | None:
                return {"taskId": {"SECRET-MARKER": "prompt text"}}

        task_source = HttpClaimTaskSource(
            client=InvalidClaimClient(),
            claim_path="/internal/ai-worker/tasks/claim",
            snapshot_path_template="/internal/ai-worker/tasks/{task_id}/snapshot",
            llm_credentials_path_template="/internal/ai-worker/tasks/{task_id}/llm-credentials",
            worker_id="worker-local",
        )

        with self.assertRaises(TaskSourceError) as raised:
            task_source.poll_task()

        self.assertNotIn("SECRET-MARKER", str(raised.exception))
        self.assertIn("任务领取响应校验失败", str(raised.exception))

    def test_poll_task_keeps_non_api_task_type_without_failing(self) -> None:
        class FunctionalTaskClient(FakePlatformHttpClient):
            def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any] | None:
                payload = super().post(path, json_body)
                assert payload is not None
                payload["taskType"] = "functional_case_generate"
                return payload

            def snapshot(
                self, path: str, params: dict[str, Any] | None = None
            ) -> dict[str, Any] | None:
                payload = super().snapshot(path, params)
                assert payload is not None
                payload["taskType"] = "functional_case_generate"
                payload["run"]["taskType"] = "functional_case_generate"
                payload["run"]["sourceType"] = "requirement"
                payload["run"]["sourceFormat"] = "requirement_understanding_json"
                payload["run"]["sourceFormatVersion"] = "0.2"
                payload["run"]["sourceContent"] = '{"artifactType":"readable_requirement_material"}'
                return payload

        task_source = HttpClaimTaskSource(
            client=FunctionalTaskClient(),
            claim_path="/internal/ai-worker/tasks/claim",
            snapshot_path_template="/internal/ai-worker/tasks/{task_id}/snapshot",
            llm_credentials_path_template="/internal/ai-worker/tasks/{task_id}/llm-credentials",
            worker_id="worker-local",
        )

        task = task_source.poll_task()

        self.assertIsNotNone(task)
        assert task is not None
        self.assertEqual("functional_case_generate", task.task_type)
        self.assertEqual("requirement", task.payload.source_type)
        self.assertEqual("requirement_understanding_json", task.payload.source_format)
        self.assertEqual("0.2", task.payload.source_format_version)
        self.assertEqual("", task.payload.document_type)
        self.assertEqual(
            '{"artifactType":"readable_requirement_material"}', task.payload.source_content
        )

    def test_poll_ui_repository_task_maps_source_identity(self) -> None:
        class UiRepositoryTaskClient(FakePlatformHttpClient):
            def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any] | None:
                payload = super().post(path, json_body)
                assert payload is not None
                payload["taskType"] = "ui_case_generate"
                return payload

            def snapshot(
                self, path: str, params: dict[str, Any] | None = None
            ) -> dict[str, Any] | None:
                payload = super().snapshot(path, params)
                assert payload is not None
                payload["taskType"] = "ui_case_generate"
                payload["run"].update(
                    {
                        "taskType": "ui_case_generate",
                        "sourceKind": "repository",
                        "sourceRepository": {
                            "bindingId": "binding-1",
                            "repositoryId": "repo-1",
                            "pathWithNamespace": "team/web-admin",
                            "branch": "main",
                            "commit": "a1b2c3d",
                            "commitMode": "profile",
                        },
                        "sourceCommit": "a1b2c3d",
                        "bindings": [
                            {
                                "bindingId": "binding-1",
                                "repositoryId": "repo-1",
                                "instanceUrl": "https://gitlab.example.com",
                                "pathWithNamespace": "team/web-admin",
                                "branch": "main",
                                "headCommit": "a1b2c3d",
                                "cloneUrl": "https://gitlab.example.com/team/web-admin.git",
                                "connectionId": "conn-1",
                            }
                        ],
                        "gitlabCredentialsUrl": (
                            "/internal/ai-worker/tasks/worker-task-1/gitlab-credentials"
                        ),
                    }
                )
                return payload

        task = HttpClaimTaskSource(
            client=UiRepositoryTaskClient(),
            claim_path="/claim",
            snapshot_path_template="/snapshot/{task_id}",
            llm_credentials_path_template="/credentials/{task_id}",
            worker_id="worker",
        ).poll_task()

        self.assertIsNotNone(task)
        assert task is not None
        self.assertEqual("repo-1", task.payload.metadata["sourceRepository"]["repositoryId"])
        self.assertEqual("a1b2c3d", task.payload.metadata["sourceCommit"])
        self.assertEqual(
            "/internal/ai-worker/tasks/worker-task-1/gitlab-credentials",
            task.gitlab_credentials_url,
        )
        self.assertEqual(1, len(task.bindings))
        self.assertEqual("a1b2c3d", task.bindings[0].head_commit)

    def test_poll_functional_task_reads_source_format(self) -> None:
        class FunctionalFormatTaskClient(FakePlatformHttpClient):
            def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any] | None:
                payload = super().post(path, json_body)
                assert payload is not None
                payload["taskType"] = "functional_case_generate"
                return payload

            def snapshot(
                self, path: str, params: dict[str, Any] | None = None
            ) -> dict[str, Any] | None:
                payload = super().snapshot(path, params)
                assert payload is not None
                payload["taskType"] = "functional_case_generate"
                payload["run"]["taskType"] = "functional_case_generate"
                payload["run"]["sourceType"] = "requirement"
                payload["run"]["sourceFormat"] = "requirement_understanding_json"
                payload["run"]["sourceFormatVersion"] = "0.2"
                payload["run"]["sourceContent"] = '{"artifactType":"readable_requirement_material"}'
                return payload

        task_source = HttpClaimTaskSource(
            client=FunctionalFormatTaskClient(),
            claim_path="/internal/ai-worker/tasks/claim",
            snapshot_path_template="/internal/ai-worker/tasks/{task_id}/snapshot",
            llm_credentials_path_template="/internal/ai-worker/tasks/{task_id}/llm-credentials",
            worker_id="worker-local",
        )

        task = task_source.poll_task()

        self.assertIsNotNone(task)
        assert task is not None
        self.assertEqual("functional_case_generate", task.task_type)
        self.assertEqual("requirement", task.payload.source_type)
        self.assertEqual("requirement_understanding_json", task.payload.source_format)
        self.assertEqual("0.2", task.payload.source_format_version)
        self.assertEqual("", task.payload.document_type)

    def test_poll_functional_task_does_not_infer_format_from_document_type(self) -> None:
        class FunctionalDocumentTaskClient(FakePlatformHttpClient):
            def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any] | None:
                payload = super().post(path, json_body)
                assert payload is not None
                payload["taskType"] = "functional_case_generate"
                return payload

            def snapshot(
                self, path: str, params: dict[str, Any] | None = None
            ) -> dict[str, Any] | None:
                payload = super().snapshot(path, params)
                assert payload is not None
                payload["taskType"] = "functional_case_generate"
                payload["run"]["taskType"] = "functional_case_generate"
                payload["run"].pop("sourceType", None)
                payload["run"]["documentType"] = "text"
                payload["run"]["sourceContent"] = "功能测试需求文本"
                return payload

        task_source = HttpClaimTaskSource(
            client=FunctionalDocumentTaskClient(),
            claim_path="/internal/ai-worker/tasks/claim",
            snapshot_path_template="/internal/ai-worker/tasks/{task_id}/snapshot",
            llm_credentials_path_template="/internal/ai-worker/tasks/{task_id}/llm-credentials",
            worker_id="worker-local",
        )

        task = task_source.poll_task()

        self.assertIsNotNone(task)
        assert task is not None
        self.assertEqual("functional_case_generate", task.task_type)
        self.assertEqual("requirement", task.payload.source_type)
        self.assertEqual("", task.payload.source_format)
        self.assertEqual("", task.payload.document_type)

    def test_poll_task_maps_requirement_analysis_snapshot(self) -> None:
        class RequirementAnalysisTaskClient(FakePlatformHttpClient):
            def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any] | None:
                self.claim_called = True
                self.last_claim_path = path
                self.last_claim_body = json_body
                return {
                    "id": "claim-lease-req-1",
                    "taskId": "worker-task-1",
                    "taskType": "requirement_analysis",
                    "attemptId": "run-1",
                    "generateTaskId": "task-1",
                    "projectId": "project-1",
                    "sprintId": "sprint-1",
                    "requirementId": "requirement-1",
                    "llmConnectionId": "llm-connection-1",
                    "checkpointEnabled": False,
                    "currentStage": "",
                    "leaseSeconds": 30,
                }

            def snapshot(
                self, path: str, params: dict[str, Any] | None = None
            ) -> dict[str, Any] | None:
                self.snapshot_called = True
                self.last_snapshot_path = path
                return {
                    "taskType": "requirement_analysis",
                    "checkpointEnabled": False,
                    "currentStage": "",
                    "configJson": "{}",
                    "run": {
                        "taskId": "task-1",
                        "attemptId": "run-1",
                        "taskType": "requirement_analysis",
                        "name": "Login requirement analysis",
                        "projectId": "project-1",
                        "sprintId": "sprint-1",
                        "requirementId": "requirement-1",
                        "documentType": "word",
                        "documentDownloadUrl": "/internal/ai-worker/tasks/worker-task-1/requirement-document",
                        "instruction": "重点分析异常场景和歧义点",
                    },
                }

        client = RequirementAnalysisTaskClient()
        task_source = HttpClaimTaskSource(
            client=client,
            claim_path="/internal/ai-worker/tasks/claim",
            snapshot_path_template="/internal/ai-worker/tasks/{task_id}/snapshot",
            llm_credentials_path_template="/internal/ai-worker/tasks/{task_id}/llm-credentials",
            worker_id="worker-local",
        )

        task = task_source.poll_task()

        self.assertTrue(client.claim_called)
        self.assertTrue(client.snapshot_called)
        self.assertTrue(client.credentials_called)
        self.assertEqual(
            "/internal/ai-worker/tasks/worker-task-1/llm-credentials", client.last_credentials_path
        )
        self.assertIsNotNone(task)
        assert task is not None
        self.assertEqual("worker-task-1", task.task_id)
        self.assertEqual("run-1", task.attempt_id)
        self.assertEqual("task-1", task.generate_task_id)
        self.assertEqual("requirement_analysis", task.task_type)
        self.assertEqual("project-1", task.project_id)
        self.assertEqual("sprint-1", task.sprint_id)
        self.assertEqual("requirement-1", task.requirement_id)
        self.assertEqual("word", task.payload.source_type)
        self.assertEqual("word", task.payload.document_type)
        self.assertEqual("", task.payload.source_content)
        self.assertEqual(
            "/internal/ai-worker/tasks/worker-task-1/requirement-document",
            task.payload.document_download_url,
        )
        self.assertEqual("重点分析异常场景和歧义点", task.payload.extra_instruction)
        self.assertEqual("{}", task.config_json)

    def test_poll_task_infers_requirement_document_type_from_docx_source_type(self) -> None:
        class RequirementAnalysisDocxClient(FakePlatformHttpClient):
            def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any] | None:
                payload = super().post(path, json_body)
                assert payload is not None
                payload["taskType"] = "requirement_analysis"
                payload["llmConnectionId"] = ""
                return payload

            def snapshot(
                self, path: str, params: dict[str, Any] | None = None
            ) -> dict[str, Any] | None:
                return {
                    "taskType": "requirement_analysis",
                    "run": {
                        "taskId": "task-1",
                        "attemptId": "run-1",
                        "taskType": "requirement_analysis",
                        "name": "Docx requirement analysis",
                        "projectId": "project-1",
                        "sprintId": "sprint-1",
                        "requirementId": "requirement-1",
                        "sourceType": "docx",
                        "sourceContent": "",
                        "documentDownloadUrl": "/internal/ai-worker/tasks/worker-task-1/requirement-document",
                        "instruction": "",
                    },
                }

        task_source = HttpClaimTaskSource(
            client=RequirementAnalysisDocxClient(),
            claim_path="/internal/ai-worker/tasks/claim",
            snapshot_path_template="/internal/ai-worker/tasks/{task_id}/snapshot",
            llm_credentials_path_template="/internal/ai-worker/tasks/{task_id}/llm-credentials",
            worker_id="worker-local",
        )

        task = task_source.poll_task()

        self.assertIsNotNone(task)
        assert task is not None
        self.assertEqual("word", task.payload.source_type)
        self.assertEqual("word", task.payload.document_type)

    def test_poll_document_task_prefers_document_type_over_openapi_source_type(self) -> None:
        class ConflictingDocumentTypeClient(FakePlatformHttpClient):
            def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any] | None:
                payload = super().post(path, json_body)
                assert payload is not None
                payload["taskType"] = "requirement_analysis"
                return payload

            def snapshot(
                self, path: str, params: dict[str, Any] | None = None
            ) -> dict[str, Any] | None:
                payload = super().snapshot(path, params)
                assert payload is not None
                payload["taskType"] = "requirement_analysis"
                payload["run"]["taskType"] = "requirement_analysis"
                payload["run"]["sourceType"] = "openapi"
                payload["run"]["documentType"] = "docx"
                payload["run"]["sourceContent"] = "需求文档正文"
                return payload

        task_source = HttpClaimTaskSource(
            client=ConflictingDocumentTypeClient(),
            claim_path="/internal/ai-worker/tasks/claim",
            snapshot_path_template="/internal/ai-worker/tasks/{task_id}/snapshot",
            llm_credentials_path_template="/internal/ai-worker/tasks/{task_id}/llm-credentials",
            worker_id="worker-local",
        )

        task = task_source.poll_task()

        self.assertIsNotNone(task)
        assert task is not None
        self.assertEqual("requirement_analysis", task.task_type)
        self.assertEqual("word", task.payload.document_type)
        self.assertEqual("word", task.payload.source_type)

    def test_poll_task_normalizes_requirement_document_type_docx_alias(self) -> None:
        class RequirementAnalysisDocxDocumentTypeClient(FakePlatformHttpClient):
            def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any] | None:
                payload = super().post(path, json_body)
                assert payload is not None
                payload["taskType"] = "requirement_analysis"
                payload["llmConnectionId"] = ""
                return payload

            def snapshot(
                self, path: str, params: dict[str, Any] | None = None
            ) -> dict[str, Any] | None:
                return {
                    "taskType": "requirement_analysis",
                    "run": {
                        "taskId": "task-1",
                        "attemptId": "run-1",
                        "taskType": "requirement_analysis",
                        "name": "Docx requirement analysis",
                        "projectId": "project-1",
                        "sprintId": "sprint-1",
                        "requirementId": "requirement-1",
                        "documentType": "docx",
                        "sourceContent": "",
                        "documentDownloadUrl": "/internal/ai-worker/tasks/worker-task-1/requirement-document",
                        "instruction": "",
                    },
                }

        task_source = HttpClaimTaskSource(
            client=RequirementAnalysisDocxDocumentTypeClient(),
            claim_path="/internal/ai-worker/tasks/claim",
            snapshot_path_template="/internal/ai-worker/tasks/{task_id}/snapshot",
            llm_credentials_path_template="/internal/ai-worker/tasks/{task_id}/llm-credentials",
            worker_id="worker-local",
        )

        task = task_source.poll_task()

        self.assertIsNotNone(task)
        assert task is not None
        self.assertEqual("word", task.payload.document_type)

    def test_poller_returns_polled_task(self) -> None:
        client = FakePlatformHttpClient()
        task_source = HttpClaimTaskSource(
            client=client,
            claim_path="/internal/ai-worker/tasks/claim",
            snapshot_path_template="/internal/ai-worker/tasks/{task_id}/snapshot",
            llm_credentials_path_template="/internal/ai-worker/tasks/{task_id}/llm-credentials",
            worker_id="worker-local",
        )

        poller = TaskPoller(task_source)
        task = poller.poll()

        self.assertIsNotNone(task)
        assert task is not None
        self.assertEqual("worker-task-1", task.task_id)


if __name__ == "__main__":
    unittest.main()
