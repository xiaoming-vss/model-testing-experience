"""Typed worker configuration models."""

from __future__ import annotations

import os
from typing import Literal, TypeAlias

from pydantic import BaseModel, Field, field_validator

from testing_agent_ai_worker.platform.task_paths import task_path

# Prefix of every control-plane endpoint that addresses the AI queue or one AI task.
AI_WORKER_TASKS_PATH = "/internal/ai-worker/tasks"


class WorkerConfig(BaseModel):
    # Empty selects "ai-worker-<hostname>", the Pod name on Kubernetes. The control
    # plane checks task ownership by this id, so replicas must not share one.
    worker_id: str = ""
    poll_interval_seconds: int = 10
    heartbeat_interval_seconds: int = 15
    max_concurrent_tasks: int = 2
    point_draft_concurrency: int = Field(default=4, ge=1, le=32)
    detailed_case_concurrency: int = Field(default=4, ge=1, le=32)
    traceable_review_concurrency: int = Field(default=4, ge=1, le=32)
    traceable_review_global_concurrency: int = Field(default=4, ge=1, le=32)
    run_once: bool = False


class PlatformConfig(BaseModel):
    base_url: str = ""
    worker_token: str = ""
    task_claim_path: str = f"{AI_WORKER_TASKS_PATH}/claim"
    task_snapshot_path: str = f"{AI_WORKER_TASKS_PATH}/{{task_id}}/snapshot"
    task_started_path: str = f"{AI_WORKER_TASKS_PATH}/{{task_id}}/started"
    task_heartbeat_path: str = f"{AI_WORKER_TASKS_PATH}/{{task_id}}/heartbeat"
    task_progress_path: str = f"{AI_WORKER_TASKS_PATH}/{{task_id}}/progress"
    task_completed_path: str = f"{AI_WORKER_TASKS_PATH}/{{task_id}}/completed"
    task_llm_credentials_path: str = f"{AI_WORKER_TASKS_PATH}/{{task_id}}/llm-credentials"
    request_timeout_seconds: float = 60.0

    @field_validator(
        "task_snapshot_path",
        "task_started_path",
        "task_heartbeat_path",
        "task_progress_path",
        "task_completed_path",
        "task_llm_credentials_path",
    )
    @classmethod
    def validate_task_route(cls, value: str) -> str:
        task_path(value, "task")
        return value


class NanobotConfig(BaseModel):
    backend: Literal["nanobot"] = "nanobot"
    runtime_root: str = ""
    stream_idle_timeout_seconds: float = Field(default=300.0, gt=0, allow_inf_nan=False)
    provider_request_timeout_seconds: float | None = None


class PiConfig(BaseModel):
    backend: Literal["pi"] = "pi"
    runtime_root: str = ""
    stream_idle_timeout_seconds: float = Field(default=300.0, gt=0, allow_inf_nan=False)
    executable: str = "pi"
    run_timeout_seconds: float = Field(default=1800, gt=0, allow_inf_nan=False)
    api: Literal["openai-completions", "openai-responses", "anthropic-messages"] = (
        "openai-completions"
    )
    context_window_tokens: int = Field(default=500000, gt=0)
    max_output_tokens: int = Field(default=131072, gt=0)
    reasoning: bool = True
    thinking_level: Literal["off", "minimal", "low", "medium", "high", "xhigh", "max"] = "max"


AgentBackendConfig: TypeAlias = NanobotConfig | PiConfig


class AgentConfig(BaseModel):
    """执行底座选择：`backend` 决定实际生效的子配置。"""

    backend: Literal["nanobot", "pi"] = "nanobot"
    nanobot: NanobotConfig = NanobotConfig()
    pi: PiConfig = PiConfig()

    @property
    def active(self) -> AgentBackendConfig:
        return self.pi if self.backend == "pi" else self.nanobot


class CodeRiskAnalysisConfig(BaseModel):
    git_timeout_seconds: float = Field(default=300.0, gt=0, allow_inf_nan=False)
    workspace_retention_hours: float = Field(default=24.0, gt=0, allow_inf_nan=False)
    max_diff_chars: int = Field(default=1_000_000, gt=0)
    max_repos: int = Field(default=20, gt=0)


class RepositoryProfileConfig(BaseModel):
    git_timeout_seconds: float = Field(default=300.0, gt=0, allow_inf_nan=False)
    workspace_retention_hours: float = Field(default=24.0, gt=0, allow_inf_nan=False)
    max_repos: int = Field(default=20, gt=0)
    max_output_chars: int = Field(default=100_000, gt=0)


class UiGenerationConfig(BaseModel):
    """UI 生成仓库源码准备:单仓库 checkout 的超时、保留和大小限制。"""

    git_timeout_seconds: float = Field(default=300.0, gt=0, allow_inf_nan=False)
    workspace_retention_hours: float = Field(default=24.0, gt=0, allow_inf_nan=False)
    # 只统计 checkout 后的工作树(不含 .git);超限直接失败,避免把异常大仓库交给模型。
    max_repo_size_mb: float = Field(default=500.0, gt=0, allow_inf_nan=False)
    max_repo_files: int = Field(default=200_000, gt=0)
    # 一次 UI 首阶段尝试共用的浏览器核验预算；超时保留已完成的源码盘点和核验结果。
    browser_exploration_seconds: float = Field(default=900.0, gt=0, allow_inf_nan=False)
    # 一次尝试最多访问的页面/容器状态数；超出的状态保留未核验记录。
    browser_max_states: int = Field(default=12, gt=0)
    # 仅用于自签名证书的内部测试环境；开启后不再校验证书，可能暴露登录凭据。
    browser_ignore_https_errors: bool = False
    browser_executable_path: str = ""
    recorded_engine: Literal["mcp", "browser_use"] = "mcp"
    browser_use_use_vision: bool = True
    browser_use_max_steps: int = Field(default=60, ge=5, le=120)

    def recording_options(self) -> tuple[str, bool]:
        engine = os.getenv("MTX_UI_RECORDED_ENGINE", self.recorded_engine).strip().lower()
        vision = (
            os.getenv("MTX_BROWSER_USE_VISION", str(self.browser_use_use_vision)).strip().lower()
        )
        if engine not in {"mcp", "browser_use"}:
            raise ValueError("MTX_UI_RECORDED_ENGINE 必须是 mcp 或 browser_use")
        if engine == "browser_use" and vision not in {"1", "true", "0", "false"}:
            raise ValueError("MTX_BROWSER_USE_VISION 必须是 0、1、true 或 false")
        return engine, vision in {"1", "true"}


class LoggingConfig(BaseModel):
    level: str = "INFO"
    console: bool = True
    dir: str = "logs"
    filename: str = "worker.log"
    retention_days: int = 7


class Settings(BaseModel):
    worker: WorkerConfig = WorkerConfig()
    platform: PlatformConfig = PlatformConfig()
    agent: AgentConfig = AgentConfig()
    code_risk_analysis: CodeRiskAnalysisConfig = CodeRiskAnalysisConfig()
    repository_profile: RepositoryProfileConfig = RepositoryProfileConfig()
    ui_generation: UiGenerationConfig = UiGenerationConfig()
    logging: LoggingConfig = LoggingConfig()
