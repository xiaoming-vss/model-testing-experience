"""Functional test case generation executor."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import ExitStack
from datetime import datetime
from threading import BoundedSemaphore
from uuid import uuid4

from testing_agent_ai_worker.agent.cancellation import ensure_task_active, run_task_async
from testing_agent_ai_worker.agent.config_builder import task_config_path
from testing_agent_ai_worker.agent.paths import resolve_task_workspace
from testing_agent_ai_worker.config.models import AgentBackendConfig
from testing_agent_ai_worker.core.errors import AgentOutputError
from testing_agent_ai_worker.models.execution import (
    TaskProgress,
    TaskReporter,
    TaskResult,
    TaskStatus,
)
from testing_agent_ai_worker.models.task import Task
from testing_agent_ai_worker.platform.schemas import (
    FUNCTIONAL_SOURCE_FORMAT,
    FUNCTIONAL_SOURCE_FORMAT_VERSION,
)
from testing_agent_ai_worker.tasks.functional_case_generate.batch_checkpoint import (
    BatchCheckpoint,
    skill_digest,
)
from testing_agent_ai_worker.tasks.functional_case_generate.chain import (
    run_functional_skill_step,
)
from testing_agent_ai_worker.tasks.functional_case_generate.checkpoint import (
    execute_checkpoint_task,
    functional_stage_skill,
)
from testing_agent_ai_worker.tasks.functional_case_generate.detailed_batches import (
    run_functional_detailed_case_batches,
)
from testing_agent_ai_worker.tasks.retention import active_batches, remove_batches
from testing_agent_ai_worker.worker.runner import TaskExecutor

from .module_execution import report_preparation
from .point_disputes import RecheckPoints
from .preparation_cache import failed_preparation
from .validation import ValidationContext, context

# source_content 是控制面冻结的已审核材料整理 JSON，以文本传递给技能。
LOGGER = logging.getLogger("testing_agent_ai_worker")


def _resolve_functional_source_format(task: Task) -> str:
    return (task.payload.source_format or "").strip().lower()


def _validate_functional_source(task: Task) -> str:
    """在调用模型前确认功能输入契约；返回空字符串表示通过。"""

    source_format = _resolve_functional_source_format(task)
    if not source_format:
        return f"功能用例输入缺少 source_format（期望 {FUNCTIONAL_SOURCE_FORMAT}）"
    if source_format != FUNCTIONAL_SOURCE_FORMAT:
        return f"不支持的 source_format: {source_format}（期望 {FUNCTIONAL_SOURCE_FORMAT}）"
    source_format_version = (task.payload.source_format_version or "").strip()
    if source_format_version != FUNCTIONAL_SOURCE_FORMAT_VERSION:
        return (
            f"不支持的 source_format_version: {source_format_version or '空'}"
            f"（期望 {FUNCTIONAL_SOURCE_FORMAT_VERSION}）"
        )
    raw = (task.payload.source_content or "").strip()
    if not raw:
        return "功能用例输入缺少 sourceContent"
    try:
        material = json.loads(raw)
    except (TypeError, ValueError) as exc:
        return f"功能用例输入不是合法 JSON: {exc}"
    if not isinstance(material, dict):
        return "功能用例输入必须是 JSON 对象"
    artifact_type = material.get("artifactType")
    if artifact_type != "readable_requirement_material":
        return f"功能用例输入不是需求理解产物: artifactType={artifact_type or '空'}"
    return ""


def _resume_detailed(execute_pass, checkpoint: BatchCheckpoint, task: Task):
    """Retry transport independently of narrowing newly disputed review targets."""
    session = None
    for delay in (10, 30, None):
        ensure_task_active()
        try:
            while True:
                try:
                    result = execute_pass(session)
                    break
                except RecheckPoints:
                    ensure_task_active()
                    checkpoint.restart()
                    session = f"{task.session_key}:narrow:{uuid4().hex}"
        except AgentOutputError as exc:
            if not exc.transient or delay is None:
                raise
            LOGGER.warning(
                "functional_resume task_id=%s run_id=%s reason=%s delay_seconds=%d",
                task.task_id,
                task.attempt_id,
                exc.reason,
                delay,
            )
            report_preparation("recovering")
            run_task_async(asyncio.sleep(delay))
            ensure_task_active()
            checkpoint.restart()
            session = f"{task.session_key}:recover:{uuid4().hex}"
        else:
            if session:
                LOGGER.info(
                    "functional_resumed task_id=%s run_id=%s hits=%d",
                    task.task_id,
                    task.attempt_id,
                    checkpoint.hits,
                )
            return result


class FunctionalCaseExecutor(TaskExecutor):
    """执行功能测试用例生成的一个阶段。"""

    def __init__(
        self,
        *,
        agent_config: AgentBackendConfig,
        skill_runner=run_functional_skill_step,
        detailed_batch_runner=run_functional_detailed_case_batches,
        attachment_downloader=None,
        point_draft_concurrency: int = 4,
        detailed_case_concurrency: int = 4,
        review_concurrency: int = 4,
        review_limiter: BoundedSemaphore | None = None,
    ) -> None:
        self.agent_config = agent_config
        self.point_draft_concurrency = point_draft_concurrency
        self.detailed_case_concurrency = detailed_case_concurrency
        self.review_concurrency = review_concurrency
        self.review_limiter = review_limiter or BoundedSemaphore(review_concurrency)
        self.skill_runner = skill_runner
        self.detailed_batch_runner = detailed_batch_runner
        self.attachment_downloader = attachment_downloader

    def execute(self, task: Task, started_at: datetime, progress_callback) -> TaskResult | None:
        if task.task_type != "functional_case_generate":
            return TaskResult.failed(task, started_at, f"不支持的任务类型: {task.task_type}")
        source_error = _validate_functional_source(task)
        if source_error:
            return TaskResult.failed(task, started_at, source_error)

        skill_name = functional_stage_skill(task)
        workspace = resolve_task_workspace(self.agent_config, task)

        def report(event):
            stage = event["stage"]
            if stage in {"traceable_case_names", "traceable_case_audit"}:
                stage = "case_names"
            if "casePreparation" in event:
                summary = {"casePreparation": event["casePreparation"]}
            elif "moduleGeneration" in event:
                summary = {"moduleGeneration": event["moduleGeneration"]}
            else:
                summary = {"outputValidation": {**event, "stage": stage}}
            progress_callback(
                TaskProgress(
                    task_id=task.task_id,
                    attempt_id=task.attempt_id,
                    current_stage=stage,
                    stage_status="running",
                    result_summary_json=json.dumps(summary, ensure_ascii=False),
                )
            )

        checkpoint = None
        with ExitStack() as stack:
            if task.attempt_id and task.current_stage in {"case_names", "detailed_cases"}:
                credentials = task.payload.llm_credentials
                identity = [
                    task.current_stage,
                    task.config_json,
                    task.payload.extra_instruction,
                    self.agent_config.model_dump(),
                    task.payload.source_content,
                    skill_digest(workspace / "skills"),
                    getattr(credentials, "model", ""),
                    getattr(credentials, "base_url", ""),
                ]
                checkpoint = BatchCheckpoint(
                    stack.enter_context(active_batches(workspace)),
                    [task.task_id, task.attempt_id, *identity],
                )
                stack.enter_context(
                    failed_preparation(task, workspace.parent, identity, checkpoint)
                )
            token = context.set(
                ValidationContext(
                    diagnostic_dir=workspace
                    / "diagnostics"
                    / "functional-output"
                    / str(task.attempt_id)
                    / uuid4().hex,
                    report=report,
                    task_id=str(task.task_id),
                    run_id=str(task.attempt_id),
                    point_draft_concurrency=self.point_draft_concurrency,
                    detailed_case_concurrency=self.detailed_case_concurrency,
                    review_concurrency=self.review_concurrency,
                    review_limiter=self.review_limiter,
                    checkpoint=checkpoint,
                )
            )
            stack.callback(context.reset, token)
            with task_config_path(agent_config=self.agent_config, task=task) as config_path:
                self._log_execution_context(task)

                def execute_pass(recovery_session=None):
                    return execute_checkpoint_task(
                        recovery_session=recovery_session,
                        task=task,
                        started_at=started_at,
                        progress_callback=progress_callback,
                        config_path=config_path,
                        workspace=workspace,
                        skill_name=skill_name,
                        skill_runner=self.skill_runner,
                        detailed_batch_runner=self.detailed_batch_runner,
                        attachment_downloader=self.attachment_downloader,
                    )

                if task.current_stage == "detailed_cases" and checkpoint is not None:
                    try:
                        result = _resume_detailed(execute_pass, checkpoint, task)
                    except (AgentOutputError, TimeoutError, ConnectionError) as exc:
                        execution = context.get()
                        if isinstance(exc, AgentOutputError) and not exc.transient:
                            raise
                        if not execution or not execution.review_draft:
                            raise
                        ensure_task_active()
                        result = TaskResult.failed(
                            task,
                            started_at,
                            "生成连接中断或超时，已保留完成的批次，可补齐并继续审核。"
                            if execution.review_draft.get("partial")
                            else "审核连接中断或超时，已保存未审核草稿，可继续审核。",
                        )
                        result.output_yaml = json.dumps(execution.review_draft, ensure_ascii=False)
                        result.result_summary_json = '{"reviewDraft":true}'
                else:
                    result = execute_pass()
        if checkpoint is not None:
            if result is None:
                # The checkpoint callback has already saved the complete candidate.
                remove_batches(workspace, completed=checkpoint.root)
            elif result.status == TaskStatus.SUCCESS and isinstance(
                progress_callback, TaskReporter
            ):
                progress_callback.after_delivery.callback(
                    remove_batches, workspace, completed=checkpoint.root
                )
        return result

    def _log_execution_context(self, task: Task) -> None:
        credentials = task.payload.llm_credentials
        LOGGER.info(
            "functional_start task_id=%s run_id=%s backend=%s checkpoint=%s source_format=%s "
            "source_format_version=%s source_chars=%s extra_instruction_chars=%s "
            "has_credentials=%s",
            task.task_id,
            task.attempt_id,
            self.agent_config.backend,
            task.checkpoint_enabled,
            _resolve_functional_source_format(task),
            task.payload.source_format_version,
            len(task.payload.source_content or ""),
            len(task.payload.extra_instruction or ""),
            credentials is not None,
        )
