"""
用例运行器模块
执行单个测试用例
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from playwright.async_api import async_playwright

from ..contracts.types import (
    UiCaseRunResult,
    UiCaseRunSnapshot,
    UiCaseRunStatus,
    UiStepRunResult,
    WorkerConfig,
)
from ..control_plane.client import ExecutionLeaseLost
from ..core import logger
from ..core.reporting import now_iso
from .browser_cancellation import (
    await_browser_start,
    finish_browser_session,
)
from .browser_options import (
    context_options_from_suite,
    default_step_timeout_from_suite,
    launch_options_from_suite,
    screenshot_policy_from_suite,
)
from .live_preview import UiReplayLivePreview
from .playwright_session import playwright_session
from .step_executor import StepExecutionContext, StepExecutor
from .step_normalizer import enabled_case_steps
from .step_sequence import execute_steps
from .variables import StepVariableResolver


class UiCaseRunner:
    """用例运行器类"""

    def __init__(
        self, config: WorkerConfig, control_plane_client: Any | None = None
    ) -> None:
        """
        初始化用例运行器

        Args:
            config: 工作配置
            control_plane_client: 控制面客户端（可选，用于逐步解析环境变量）
        """
        self._config = config
        self._control_plane_client = control_plane_client
        self._step_executor = StepExecutor()

    async def run(self, snapshot: UiCaseRunSnapshot) -> UiCaseRunResult:
        """
        执行单个测试用例

        Args:
            snapshot: 用例运行快照

        Returns:
            用例运行结果
        """
        started_at_iso = now_iso()
        started_at = datetime.now().timestamp()

        # 创建产物目录
        artifact_dir = str(Path(self._config.artifacts_root_dir) / snapshot.run_id)
        Path(artifact_dir).mkdir(parents=True, exist_ok=True)

        steps = enabled_case_steps(snapshot.case)

        # 启动浏览器
        async with playwright_session(async_playwright, snapshot.task_id) as p:
            launch_options = launch_options_from_suite(snapshot.suite)
            context_options = context_options_from_suite(snapshot.suite)
            logger.info(
                "ui browser launch options",
                {
                    "taskId": snapshot.task_id,
                    "runId": snapshot.run_id,
                    "headless": launch_options.get("headless"),
                },
            )
            browser = await await_browser_start(p.chromium.launch(**launch_options))

            step_results: list[UiStepRunResult] = []
            error_message = ""
            status: UiCaseRunStatus = "success"
            success = True
            context = None
            trace_started = False
            live_preview: UiReplayLivePreview | None = None

            try:
                if snapshot.trigger_type == "ai_draft_replay":
                    context_options.setdefault(
                        "viewport", {"width": 1280, "height": 720}
                    )
                # 创建浏览器上下文
                context = await browser.new_context(**context_options)

                # 开启 trace
                if self._config.trace_enabled:
                    await context.tracing.start(screenshots=True, snapshots=True)
                    trace_started = True

                # 创建页面
                page = await context.new_page()
                if (
                    snapshot.trigger_type == "ai_draft_replay"
                    and self._control_plane_client is not None
                ):
                    live_preview = UiReplayLivePreview(
                        self._control_plane_client,
                        snapshot.task_id,
                        snapshot.run_id,
                        snapshot.function_case_id,
                    )
                    await live_preview.start(context, page)
                default_step_timeout = default_step_timeout_from_suite(snapshot.suite)
                resolver = (
                    StepVariableResolver(
                        self._control_plane_client,
                        snapshot.task_id,
                        snapshot.run_id,
                        draft_replay=not snapshot.case.case_id,
                    )
                    if self._control_plane_client is not None
                    else None
                )
                execution_context = StepExecutionContext(
                    page=page,
                    artifact_dir=artifact_dir,
                    default_step_timeout_ms=default_step_timeout,
                    variables=resolver,
                    file_client=self._control_plane_client,
                    task_id=snapshot.task_id,
                    live_preview=live_preview,
                )
                screenshot_policy = screenshot_policy_from_suite(snapshot.suite)

                failure = await execute_steps(
                    self._step_executor,
                    execution_context,
                    steps,
                    step_results,
                    screenshot_policy,
                )
                if failure is not None:
                    success = False
                    status = "failed"
                    error_message = failure

            except ExecutionLeaseLost:
                raise
            except Exception as e:
                success = False
                status = "error"
                error_message = str(e)

            finally:
                if live_preview is not None:
                    await live_preview.stop()
                trace_path = await finish_browser_session(
                    browser,
                    context,
                    snapshot.task_id,
                    str(Path(artifact_dir) / "trace.zip") if trace_started else None,
                )
            if trace_started and not trace_path and not error_message:
                success = False
                status = "error"
                error_message = "浏览器 Trace 保存失败"

        return UiCaseRunResult(
            task_id=snapshot.task_id,
            run_id=snapshot.run_id,
            case_id=snapshot.case.case_id,
            status=status,
            success=success,
            started_at=started_at_iso,
            finished_at=now_iso(),
            duration_ms=int((datetime.now().timestamp() - started_at) * 1000),
            step_results=step_results,
            trace_path=trace_path,
            error_message=error_message or None,
        )
