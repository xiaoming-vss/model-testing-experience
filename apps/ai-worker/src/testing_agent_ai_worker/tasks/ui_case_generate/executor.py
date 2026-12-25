"""UI test case generation executor."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

import yaml
from pydantic import ValidationError

from testing_agent_ai_worker.agent.config_builder import task_config_path
from testing_agent_ai_worker.agent.paths import resolve_task_workspace
from testing_agent_ai_worker.agent.prompt_step import run_agent_prompt
from testing_agent_ai_worker.agent.skill_step import run_skill_step
from testing_agent_ai_worker.config.models import AgentBackendConfig, UiGenerationConfig
from testing_agent_ai_worker.core.errors import UserFacingError, validation_error_message
from testing_agent_ai_worker.models.execution import TaskResult, TaskStatus
from testing_agent_ai_worker.models.task import GitlabCredentials, Task
from testing_agent_ai_worker.platform.http_client import PlatformHttpClient
from testing_agent_ai_worker.platform.task_reads import read_task_input
from testing_agent_ai_worker.tasks.git_workspace import (
    GitWorkspaceError,
    retain_failed_workspace,
    task_run_root,
)
from testing_agent_ai_worker.tasks.output_repair import parse_yaml
from testing_agent_ai_worker.tasks.result_summary import build_task_result_summary
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError
from testing_agent_ai_worker.tasks.ui_case_generate.missing_fields import draft_step_for_validation
from testing_agent_ai_worker.tasks.ui_case_generate.repository_source import (
    PinnedRepositorySourcePreparer,
    RepositorySource,
    RepositorySourceError,
    RepositorySourcePreparer,
    build_credentials_fetcher,
    cleanup_repository_source,
)
from testing_agent_ai_worker.worker.runner import TaskExecutor

from . import chain
from .ui_step_extract import normalize_save_to
from .ui_variable_template import TOKEN_PATTERN, validate_step_variables

VALID_UI_LOCATOR_TYPES = {
    "css",
    "xpath",
    "text",
    "placeholder",
    "label",
    "test_id",
    "testid",
    "role",
}
VALID_UI_COMPARATORS = {"eq", "contains"}


@dataclass(frozen=True, slots=True)
class UiKeywordRule:
    locator_required: bool
    operation: str = "optional"
    comparator_required: bool = False


UI_KEYWORD_RULES = {
    "open": UiKeywordRule(False, "required"),
    "reload": UiKeywordRule(False),
    "click": UiKeywordRule(True),
    "dblclick": UiKeywordRule(True),
    "input": UiKeywordRule(True, "required"),
    "clear": UiKeywordRule(True, "forbidden"),
    "press": UiKeywordRule(True, "required"),
    "wait_text": UiKeywordRule(True, "required"),
    "assert_text": UiKeywordRule(True, "required", True),
    "assert_visible": UiKeywordRule(True, "required"),
    "assert_hidden": UiKeywordRule(True, "required"),
    "assert_url": UiKeywordRule(False, "required", True),
    "screenshot": UiKeywordRule(False, "forbidden"),
    "sleep": UiKeywordRule(False, "required"),
}


class UiCaseExecutor(TaskExecutor):
    """解析仓库来源并调用 UI 用例生成技能。"""

    def __init__(
        self,
        *,
        agent_config: AgentBackendConfig,
        repository_source_preparer: RepositorySourcePreparer | None = None,
        credentials_fetcher: Callable[[Task], list[GitlabCredentials]] | None = None,
        ui_generation_config: UiGenerationConfig | None = None,
        client: PlatformHttpClient | None = None,
        skill_runner=run_skill_step,
        recorded_runner: Callable = run_agent_prompt,
    ) -> None:
        self.agent_config = agent_config
        self.ui_generation_config = ui_generation_config or UiGenerationConfig()
        self.repository_source_preparer = (
            repository_source_preparer
            or PinnedRepositorySourcePreparer(
                agent_config=agent_config,
                config=self.ui_generation_config,
            )
        )
        self.credentials_fetcher = credentials_fetcher or (
            build_credentials_fetcher(client) if client is not None else None
        )
        self.skill_runner = skill_runner
        self.recorded_runner = recorded_runner
        self.client = client

    def execute(self, task: Task, started_at: datetime, progress_callback) -> TaskResult | None:
        if task.task_type != "ui_case_generate":
            return self._failure(task, started_at, f"不支持的任务类型: {task.task_type}")

        repository_source: RepositorySource | None = None
        repository_run_root: Path | None = None
        try:
            chain.validate_ui_stage_task(task)
            workspace = resolve_task_workspace(self.agent_config, task)
            repository_run_root = task_run_root(self.agent_config, task)
            recorded = chain.is_recorded(task)
            source_root = None
            if not recorded or (task.bindings and task.payload.metadata.get("sourceRepository")):
                source_root, repository_source = self._prepare_repository_source(task)
            with task_config_path(agent_config=self.agent_config, task=task) as config_path:
                if recorded:
                    from .recorded_executor import execute_recorded

                    if self.client is None:
                        raise UserFacingError("录制式 UI 生成需要控制面连接")
                    result = execute_recorded(
                        task=task,
                        started_at=started_at,
                        progress_callback=progress_callback,
                        source_root=source_root,
                        workspace=workspace,
                        config_path=config_path,
                        settings=self.ui_generation_config,
                        prompt_runner=self.recorded_runner,
                        agent_config=self.agent_config,
                        client=self.client,
                    )
                elif task.current_stage == "ui_surface" and task.payload.metadata.get(
                    "uiSurfaceMaterial"
                ):
                    from .surface import execute_surface

                    client = self.client
                    if client is None:
                        raise UserFacingError("浏览器凭据接口未配置")
                    execute_surface(
                        task=task,
                        source_root=source_root,
                        workspace=workspace,
                        config_path=config_path,
                        progress_callback=progress_callback,
                        get=lambda path: read_task_input(client, path),
                        settings=self.ui_generation_config,
                        skill_runner=self.skill_runner,
                    )
                    result = None
                else:
                    result = chain.execute_stage(
                        task=task,
                        started_at=started_at,
                        progress_callback=progress_callback,
                        source_root=source_root,
                        workspace=workspace,
                        config_path=config_path,
                        skill_runner=self.skill_runner,
                        validate_yaml=_validate_ui_stage_yaml,
                        source_metadata=repository_source.metadata,
                    )
            self._cleanup_repository_source(repository_source, success=True)
            return result
        except (OSError, ValueError, yaml.YAMLError, RepositorySourceError) as error:
            self._cleanup_failed_source(repository_source, repository_run_root)
            # Our validators write for the user; pydantic's default text repeats the draft.
            message = (
                validation_error_message(error)
                if isinstance(error, ValidationError)
                else str(error)
            )
            return self._failure(task, started_at, message)
        except Exception:
            # 未知异常仍按 worker 既有协议向上抛出,但仓库工作区必须保留供排查。
            self._cleanup_failed_source(repository_source, repository_run_root)
            raise

    def _prepare_repository_source(self, task: Task) -> tuple[Path, RepositorySource]:
        if self.credentials_fetcher is None or self.repository_source_preparer is None:
            raise RepositorySourceError("worker 未配置 GitLab 凭据获取")
        try:
            credentials = self.credentials_fetcher(task)
        except RepositorySourceError:
            raise
        except Exception as error:
            raise RepositorySourceError("GitLab 凭据不可用，请检查个人授权后重试") from error
        if not credentials:
            raise RepositorySourceError("GitLab 凭据不可用，请检查个人授权后重试")
        try:
            source = self.repository_source_preparer.prepare(
                task=task,
                credentials=credentials,
            )
        except GitWorkspaceError as error:
            raise RepositorySourceError(str(error)) from error
        return source.source_root, source

    def _cleanup_repository_source(self, source: RepositorySource | None, *, success: bool) -> None:
        if source is None:
            return
        try:
            cleanup_repository_source(
                source,
                success=success,
                config=self.ui_generation_config,
            )
        except OSError:
            pass

    def _cleanup_failed_source(
        self,
        source: RepositorySource | None,
        run_root: Path | None,
    ) -> None:
        if source is not None:
            self._cleanup_repository_source(source, success=False)
            return
        if run_root is None:
            return
        try:
            retain_failed_workspace(run_root, self.ui_generation_config.workspace_retention_hours)
        except OSError:
            pass

    def _failure(self, task: Task, started_at: datetime, error_message: str) -> TaskResult:
        # Timeouts surface through OSError and may have no message of their own.
        error_message = error_message or "UI 用例生成执行失败，未返回错误信息"
        return TaskResult(
            task_id=task.task_id,
            attempt_id=task.attempt_id,
            generate_task_id=task.generate_task_id,
            status=TaskStatus.FAILED,
            error_message=error_message,
            result_summary_json=self._summary(task, "failed", 0, error_message),
            started_at=started_at,
            finished_at=datetime.now().astimezone(),
        )

    @staticmethod
    def _summary(task: Task, status: str, case_count: int, error_message: str | None) -> str:
        return build_task_result_summary(
            task=task,
            status=status,
            error_message=error_message,
            details={"caseCount": case_count},
        )


def _validate_ui_case(case: object, case_index: int) -> None:
    if not isinstance(case, dict):
        raise ModelContractError(f"第 {case_index} 条 UI 用例必须是 mapping")
    required_fields = {"name", "enabled", "stepsJson", "orderNo"}
    if not required_fields.issubset(case):
        raise ModelContractError(f"第 {case_index} 条 UI 用例缺少必填字段")
    if not isinstance(case["name"], str) or not case["name"].strip():
        raise ModelContractError(f"第 {case_index} 条 UI 用例 name 必须是非空字符串")
    if not isinstance(case["enabled"], bool):
        raise ModelContractError(f"第 {case_index} 条 UI 用例 enabled 必须是布尔值")
    if not _is_integer(case["orderNo"]) or case["orderNo"] != case_index:
        raise ModelContractError("UI 用例 orderNo 必须从 1 开始跨用例连续递增")
    if not isinstance(case["stepsJson"], list):
        raise ModelContractError(f"第 {case_index} 条 UI 用例 stepsJson 必须是 list")

    for step_index, step in enumerate(case["stepsJson"], start=1):
        _validate_ui_step(step, case_index, step_index)


def _validate_ui_step(step: object, case_index: int, step_index: int) -> None:
    prefix = f"第 {case_index} 条 UI 用例的第 {step_index} 个步骤"
    if not isinstance(step, dict):
        raise ModelContractError(f"{prefix}必须是 mapping")
    try:
        step = draft_step_for_validation(step)
    except ValueError as exc:
        raise ModelContractError(f"{prefix}: {exc}") from None
    required_fields = {"orderNo", "stepName", "keyword", "continueOnFailure", "enabled"}
    if not required_fields.issubset(step):
        raise ModelContractError(f"{prefix}缺少必填字段")
    if not _is_integer(step["orderNo"]) or step["orderNo"] != step_index:
        raise ModelContractError(f"{prefix} orderNo 必须从 1 开始连续递增")
    if not isinstance(step["stepName"], str) or not step["stepName"].strip():
        raise ModelContractError(f"{prefix} stepName 必须是非空字符串")
    if not isinstance(step["continueOnFailure"], bool):
        raise ModelContractError(f"{prefix} continueOnFailure 必须是布尔值")
    if not isinstance(step["enabled"], bool):
        raise ModelContractError(f"{prefix} enabled 必须是布尔值")

    keyword = step["keyword"]
    rule = UI_KEYWORD_RULES.get(keyword) if isinstance(keyword, str) else None
    if rule is None:
        raise ModelContractError(f"{prefix} keyword 不受支持")

    if rule.locator_required:
        locator_type = step.get("locatorType")
        locator_value = step.get("locatorValue")
        if not isinstance(locator_type, str) or locator_type not in VALID_UI_LOCATOR_TYPES:
            raise ModelContractError(f"{prefix} locatorType 不受支持或缺失")
        if not isinstance(locator_value, str) or not locator_value.strip():
            raise ModelContractError(f"{prefix} locatorValue 必须是非空字符串")
    elif "locatorType" in step or "locatorValue" in step:
        raise ModelContractError(f"{prefix} keyword={keyword} 不应包含 locatorType/locatorValue")

    if rule.operation == "required":
        if "operationValue" not in step or step["operationValue"] is None:
            raise ModelContractError(f"{prefix} keyword={keyword} 必须包含 operationValue")
        if isinstance(step["operationValue"], str) and not step["operationValue"].strip():
            raise ModelContractError(f"{prefix} operationValue 不能为空")
    elif rule.operation == "forbidden" and "operationValue" in step:
        raise ModelContractError(f"{prefix} keyword={keyword} 不应包含 operationValue")

    if rule.comparator_required:
        if (
            not isinstance(step.get("comparator"), str)
            or step["comparator"] not in VALID_UI_COMPARATORS
        ):
            raise ModelContractError(f"{prefix} comparator 必须是 eq 或 contains")
    elif "comparator" in step:
        raise ModelContractError(f"{prefix} keyword={keyword} 不应包含 comparator")


def _is_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_ui_stage_yaml(output_yaml: str) -> int:
    """Reject draft fields/types that the control plane cannot accept before publishing."""
    from .completion import compile_case

    parsed = parse_yaml(output_yaml)
    if not isinstance(parsed, list):
        raise ModelContractError("UI 用例结果顶层必须是 YAML list")
    cases = [compile_case(case, for_validation=True) for case in parsed]
    for index, case in enumerate(cases, 1):
        _validate_ui_case(case, index)
    case_fields = {"name", "enabled", "stepsJson", "orderNo"}
    step_fields = {
        "orderNo",
        "stepName",
        "keyword",
        "continueOnFailure",
        "enabled",
        "locatorType",
        "locatorValue",
        "operationValue",
        "comparator",
        "missingFields",
        "saveTo",
    }
    for case in cases:
        if set(case) - case_fields:
            raise ModelContractError("UI 用例包含不支持的字段")
        for raw_step in case["stepsJson"]:
            if set(raw_step) - step_fields:
                raise ModelContractError("UI 步骤包含不支持的字段")
            step = draft_step_for_validation(raw_step)
            validate_step_variables(step)
            normalize_save_to(step, field_path=f"用例 {case['orderNo']} 步骤 {step['orderNo']}")
            keyword, value = step["keyword"], step.get("operationValue")
            if keyword in {"sleep", "assert_visible", "assert_hidden"}:
                if not (
                    (_is_integer(value) and value >= 0)
                    or (
                        isinstance(value, str)
                        and (value.strip().isdigit() or TOKEN_PATTERN.search(value))
                    )
                ):
                    raise ModelContractError("等待时间必须是非负毫秒数")
            elif UI_KEYWORD_RULES[keyword].operation == "required" and not isinstance(value, str):
                raise ModelContractError("operationValue 必须是字符串")
    return len(cases)
