"""Platform task source and protocol adaptation.

调用链路：
- `TaskPoller.poll -> HttpClaimTaskSource.poll_task`
- `poll_task -> claim -> snapshot -> llm-credentials`
- `poll_task -> _to_domain_task`

这里的职责是把平台协议对象收敛成 worker 内部 `Task`，不承担实际执行逻辑。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from pydantic import ValidationError

from testing_agent_ai_worker.agent.cancellation import LeaseLostError
from testing_agent_ai_worker.core.errors import (
    safe_credential_error,
    safe_validation_error,
)
from testing_agent_ai_worker.models.task import (
    ExistingTestCases,
    GitlabCredentials,
    LlmCredentials,
    RepositoryBinding,
    RequirementInput,
    Task,
    TaskPayload,
)
from testing_agent_ai_worker.platform.errors import TaskSourceError
from testing_agent_ai_worker.platform.http_client import PlatformHttpClient
from testing_agent_ai_worker.platform.schemas import (
    PlatformClaimTask,
    PlatformGitlabCredentialsResponse,
    PlatformLlmCredentials,
    PlatformSnapshotResponse,
)
from testing_agent_ai_worker.platform.task_paths import task_path
from testing_agent_ai_worker.platform.task_reads import (
    TaskReadLease,
    bind_task_reads,
    identity_valid,
    read_task_input,
)

LOGGER = logging.getLogger(__name__)
PROTOCOL_CAPABILITIES = ("lease-proof-v1", "checkpoint-receipt-v1", "heartbeat-ack-v1")


def _recorded_metadata(run: dict[str, Any]) -> dict[str, Any]:
    if run.get("uiWorkflowVersion") != "ui_recorded/1.0":
        return {}
    environment = run.get("uiEnvironment") or run
    names = environment.get("variableNames") or [
        item.get("name") for item in environment.get("variables") or [] if isinstance(item, dict)
    ]
    return {
        "uiDraftReplayUrl": run.get("uiDraftReplayUrl"),
        "uiEnvVariablesResolveUrl": run.get("uiEnvVariablesResolveUrl"),
        "uiLivePreviewUrl": run.get("uiLivePreviewUrl"),
        "writeMode": run.get("writeMode", "read_only"),
        "retryCaseIds": run.get("retryCaseIds") or [],
        "preservedCases": run.get("preservedCases") or [],
        "uiEnvironment": {
            "environmentId": environment.get("environmentId") or environment.get("id"),
            "environmentName": environment.get("environmentName") or environment.get("name"),
            "baseUrl": environment.get("baseUrl"),
            "variableNames": [name for name in names if isinstance(name, str)],
        },
    }


def parse_gitlab_credentials(payload: dict[str, Any] | None) -> list[GitlabCredentials]:
    """解析 gitlab-credentials 端点响应。

    同一 connectionId 出现多次时聚合 repositoryIds(控制面按 connectionId 聚合,这里再做
    一次防御性合并,保证内部模型每个连接只有一个条目)。
    """

    if not payload:
        return []
    response = PlatformGitlabCredentialsResponse.model_validate(
        {**payload, "credentials": payload.get("credentials") or []}
    )
    merged: dict[str, GitlabCredentials] = {}
    for item in response.credentials:
        # 仅在 connectionId 非空时聚合;缺 connectionId 的条目不参与合并,各自独立,
        # 避免把不同连接因 base_url 相同而误并为一条。
        if not item.connection_id:
            merged[f"standalone-{len(merged)}"] = GitlabCredentials(
                connection_id="",
                base_url=item.base_url,
                access_token=item.access_token,
                repository_ids=list(item.repository_ids),
            )
            continue
        existing = merged.get(item.connection_id)
        if existing is None:
            merged[item.connection_id] = GitlabCredentials(
                connection_id=item.connection_id,
                base_url=item.base_url,
                access_token=item.access_token,
                repository_ids=list(item.repository_ids),
            )
            continue
        for repository_id in item.repository_ids:
            if repository_id not in existing.repository_ids:
                existing.repository_ids.append(repository_id)
    return list(merged.values())


class TaskSource(Protocol):
    def poll_task(self) -> Task | None: ...


@dataclass(slots=True)
class HttpClaimTaskSource:
    client: PlatformHttpClient
    claim_path: str
    snapshot_path_template: str
    llm_credentials_path_template: str
    worker_id: str
    capabilities: tuple[str, ...] = ()

    def poll_task(self) -> Task | None:
        """执行一次完整的平台任务获取流程。"""

        try:
            supports_v1 = identity_valid(self.worker_id, 120)
            capabilities = dict.fromkeys((*self.capabilities, *PROTOCOL_CAPABILITIES))
            body = {
                "workerId": self.worker_id,
                "capabilities": [
                    value
                    for value in capabilities
                    if supports_v1 or value not in PROTOCOL_CAPABILITIES
                ],
            }
            requested_at = time.monotonic()
            claim_payload = self.client.post(self.claim_path, json_body=body)
            if not claim_payload:
                return None

            try:
                claimed_task = PlatformClaimTask.model_validate(claim_payload)
            except ValidationError as exc:
                raise TaskSourceError(
                    safe_validation_error(exc, subject="任务领取响应校验失败")
                ) from None
            if not claimed_task.attempt_id.strip():
                raise TaskSourceError(
                    f"任务身份缺失(attemptId): task_id={claimed_task.task_id}; "
                    "请确认控制面与 AI Worker 同为最新版本"
                )
            if claimed_task.lease_proof is not None and not (
                identity_valid(self.worker_id, 120) and identity_valid(claimed_task.attempt_id, 64)
            ):
                raise TaskSourceError("任务领取响应包含无效的 V1 身份")
            if claimed_task.lease_proof is not None and not identity_valid(
                claimed_task.lease_proof, 4096
            ):
                raise TaskSourceError("任务领取响应包含无效的领取证明")
            deadline = requested_at + claimed_task.lease_seconds
            lease = TaskReadLease(
                self.worker_id,
                claimed_task.attempt_id,
                claimed_task.lease_proof,
                lambda: deadline,
            )
            with bind_task_reads(lease):
                return self._load_task(claimed_task, deadline)
        except LeaseLostError:
            LOGGER.warning("claimed task read stopped: worker_id=%s", self.worker_id)
            return None
        except httpx.TimeoutException:  # pragma: no cover
            raise TaskSourceError(f"领取任务超时: timeout={self.client.timeout_seconds}s") from None
        except Exception as exc:
            if isinstance(exc, TaskSourceError):
                raise
            raise TaskSourceError(f"领取任务失败: {type(exc).__name__}") from None

    def _load_task(self, claimed_task: PlatformClaimTask, deadline: float) -> Task:
        snapshot_payload = read_task_input(
            self.client, task_path(self.snapshot_path_template, claimed_task.task_id)
        )
        if not snapshot_payload:
            raise TaskSourceError(f"任务快照为空: task_id={claimed_task.task_id}")

        try:
            snapshot_response = PlatformSnapshotResponse.model_validate(snapshot_payload)
        except ValidationError as exc:
            raise TaskSourceError(safe_validation_error(exc, subject="任务快照校验失败")) from None
        task = self._to_domain_task(
            claimed_task,
            snapshot_response,
            raw_snapshot=snapshot_payload,
            lease_deadline_monotonic=deadline,
        )

        if claimed_task.llm_connection_id and self.llm_credentials_path_template:
            try:
                credentials = self._fetch_llm_credentials(task.task_id)
                task.payload.llm_credentials = credentials
            except Exception as exc:
                task.credential_error = (
                    str(exc) if isinstance(exc, TaskSourceError) else safe_credential_error(exc)
                )

        return task

    def _fetch_llm_credentials(self, task_id: str) -> LlmCredentials:
        """按当前领取任务读取模型凭证。"""

        path = task_path(self.llm_credentials_path_template, task_id)
        payload = read_task_input(self.client, path)
        if not payload:
            raise TaskSourceError(f"LLM 凭证响应为空: task_id={task_id}")
        if payload.get("taskId", task_id) != task_id:
            raise TaskSourceError("LLM 凭证与领取的 taskId 不一致")
        try:
            credentials = PlatformLlmCredentials.model_validate(payload)
        except ValidationError as exc:
            raise TaskSourceError(
                safe_validation_error(exc, subject="LLM 凭证响应校验失败")
            ) from None
        return LlmCredentials(
            model=credentials.model_id,
            api_key=credentials.api_key,
            base_url=credentials.base_url,
        )

    def _to_domain_task(
        self,
        claimed_task: PlatformClaimTask,
        snapshot_response: PlatformSnapshotResponse,
        *,
        raw_snapshot: dict[str, object],
        lease_deadline_monotonic: float,
    ) -> Task:
        """校验领取身份后读取快照，旧快照缺省的上下文沿用领取值。"""
        snapshot_task = snapshot_response.run
        if snapshot_response.task_type != claimed_task.task_type:
            raise TaskSourceError("任务快照与领取的 taskType 不一致")
        if snapshot_task.attempt_id and snapshot_task.attempt_id != claimed_task.attempt_id:
            raise TaskSourceError("任务快照与领取的 attemptId 不一致")

        checkpoint_enabled = (
            snapshot_response.checkpoint_enabled
            if snapshot_response.checkpoint_enabled is not None
            else bool(claimed_task.checkpoint_enabled)
        )
        fields = snapshot_response.model_fields_set
        current_stage = (
            snapshot_response.current_stage
            if "current_stage" in fields
            else claimed_task.current_stage
        )
        config_json = (
            snapshot_response.config_json if "config_json" in fields else claimed_task.config_json
        )
        task_type = snapshot_response.task_type
        if task_type.strip().lower() == "functional_case_generate":
            # 功能用例消费的是需求理解 JSON，不是原始需求文档；documentType 不参与格式判断。
            document_type = ""
            source_format, source_format_version = self._resolve_functional_source_format(
                snapshot_task
            )
        else:
            document_type = self._resolve_document_type(snapshot_task)
            source_format, source_format_version = "", ""
        source_type = self._resolve_source_type(task_type, snapshot_task, document_type)

        return Task(
            task_id=claimed_task.task_id,
            attempt_id=claimed_task.attempt_id,
            generate_task_id=claimed_task.generate_task_id or snapshot_task.generate_task_id,
            task_type=task_type,
            name=snapshot_task.name,
            project_id=claimed_task.project_id or snapshot_task.project_id,
            sprint_id=claimed_task.sprint_id or snapshot_task.sprint_id,
            requirement_id=claimed_task.requirement_id or snapshot_task.requirement_id,
            lease_seconds=claimed_task.lease_seconds,
            lease_deadline_monotonic=lease_deadline_monotonic,
            worker_id=self.worker_id,
            lease_proof=claimed_task.lease_proof,
            checkpoint_delivery_v1=claimed_task.checkpoint_delivery_version == 1,
            heartbeat_ack_v1=claimed_task.heartbeat_ack_version == 1,
            checkpoint_enabled=checkpoint_enabled,
            current_stage=current_stage,
            config_json=config_json,
            candidate_input=(
                snapshot_response.candidate_input.model_dump(mode="json", by_alias=True)
                if snapshot_response.candidate_input is not None
                else None
            ),
            requirement_input=(
                RequirementInput.model_validate(snapshot_task.requirement)
                if snapshot_task.requirement
                else None
            ),
            bindings=[RepositoryBinding.model_validate(item) for item in snapshot_task.bindings],
            existing_tests=(
                ExistingTestCases.model_validate(snapshot_task.existing_tests)
                if snapshot_task.existing_tests
                else ExistingTestCases()
            ),
            gitlab_credentials_url=snapshot_task.gitlab_credentials_url,
            payload=TaskPayload(
                source_content=snapshot_task.source_content,
                interfaces=snapshot_task.interfaces,
                api_match_input=snapshot_task.api_match_input,
                api_match_context=snapshot_task.api_match_context,
                software_repositories=snapshot_task.software_repositories,
                document_download_url=snapshot_task.document_download_url,
                document_type=document_type,
                source_type=source_type,
                source_format=source_format,
                source_format_version=source_format_version,
                target_scope=snapshot_task.target_scope,
                extra_instruction=snapshot_task.instruction,
                daily_metrics=snapshot_task.daily_metrics,
                metadata={
                    "workflowVersion": snapshot_task.workflow_version,
                    "uiWorkflowVersion": (raw_snapshot.get("run") or {}).get("uiWorkflowVersion"),
                    "apiWorkflowVersion": (raw_snapshot.get("run") or {}).get("apiWorkflowVersion"),
                    "uiSurfaceMaterial": (raw_snapshot.get("run") or {}).get("uiSurfaceMaterial"),
                    "uiSurfaceBrowserUrl": (raw_snapshot.get("run") or {}).get(
                        "uiSurfaceBrowserUrl"
                    ),
                    **_recorded_metadata(raw_snapshot.get("run") or {}),
                    "functionalCases": (raw_snapshot.get("run") or {}).get("functionalCases", []),
                    "documentFilename": (raw_snapshot.get("run") or {}).get("documentFilename", ""),
                    "documentFileId": (raw_snapshot.get("run") or {}).get("documentFileId", ""),
                    "sourceRepository": snapshot_task.source_repository or {},
                    "sourceCommit": snapshot_task.source_commit,
                },
            ),
        )

    @staticmethod
    def _resolve_functional_source_format(snapshot_task: object) -> tuple[str, str]:
        source_format = getattr(snapshot_task, "source_format", "").strip().lower()
        source_format_version = str(
            getattr(snapshot_task, "source_format_version", "") or ""
        ).strip()
        return source_format, source_format_version

    @staticmethod
    def _resolve_document_type(snapshot_task: object) -> str:
        document_type = getattr(snapshot_task, "document_type", "").strip().lower()
        if document_type:
            return HttpClaimTaskSource._normalize_document_type(document_type)

        source_type = getattr(snapshot_task, "source_type", "").strip().lower()
        return HttpClaimTaskSource._normalize_document_type(source_type)

    @staticmethod
    def _resolve_source_type(task_type: str, snapshot_task: object, document_type: str) -> str:
        normalized_task_type = task_type.strip().lower()
        source_type = getattr(snapshot_task, "source_type", "").strip().lower()
        if normalized_task_type == "api_case_generate":
            return source_type or "openapi"
        if normalized_task_type == "functional_case_generate":
            # 功能链路的 sourceType 是任务来源标记，不是正文格式。
            return source_type or "requirement"
        if normalized_task_type == "requirement_analysis":
            return document_type
        return source_type

    @staticmethod
    def _normalize_document_type(source_type: str) -> str:
        if source_type in {"word", "docx"}:
            return "word"
        if source_type in {"text", "txt"}:
            return "text"
        return source_type
