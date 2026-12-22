"""Worker object assembly and runtime helpers."""

from __future__ import annotations

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from testing_agent_ai_worker.agent import (
    apply_environment,
    migrate_legacy_sessions,
    resolve_runtime_paths,
)
from testing_agent_ai_worker.agent.temp_configs import sweep_task_configs
from testing_agent_ai_worker.config.loader import load_settings
from testing_agent_ai_worker.config.models import Settings
from testing_agent_ai_worker.core.errors import safe_traceback
from testing_agent_ai_worker.platform.http_client import PlatformHttpClient
from testing_agent_ai_worker.platform.result_sink import HttpResultSink
from testing_agent_ai_worker.platform.revision_attachments import (
    PlatformRevisionAttachmentDownloader,
)
from testing_agent_ai_worker.platform.skills import SkillPreparer
from testing_agent_ai_worker.platform.task_source import HttpClaimTaskSource
from testing_agent_ai_worker.tasks.api_case_generate.executor import ApiCaseExecutor
from testing_agent_ai_worker.tasks.api_interface_match.contracts import (
    CAPTURE_CAPABILITY,
    CONTEXT_VERSION,
    MATCH_CAPABILITY,
)
from testing_agent_ai_worker.tasks.api_interface_match.executor import ApiInterfaceMatchExecutor
from testing_agent_ai_worker.tasks.case_visualization.executor import CaseVisualizationExecutor
from testing_agent_ai_worker.tasks.code_risk_analysis.executor import (
    CodeRiskAnalysisExecutor,
)
from testing_agent_ai_worker.tasks.functional_case_generate.executor import (
    FunctionalCaseExecutor,
)
from testing_agent_ai_worker.tasks.git_workspace import sweep_task_artifacts
from testing_agent_ai_worker.tasks.perf_generation import PerfGenerationExecutor
from testing_agent_ai_worker.tasks.repository_profile.executor import (
    RepositoryProfileExecutor,
)
from testing_agent_ai_worker.tasks.requirement_analysis.executor import (
    RequirementAnalysisExecutor,
)
from testing_agent_ai_worker.tasks.requirement_analysis.source_downloader import (
    PlatformRequirementSourceDownloader,
)
from testing_agent_ai_worker.tasks.test_order_graph.executor import TestOrderGraphExecutor
from testing_agent_ai_worker.tasks.test_report_generate.executor import TestReportExecutor
from testing_agent_ai_worker.tasks.ui_case_generate.executor import UiCaseExecutor
from testing_agent_ai_worker.worker.checkpoint_outbox import CheckpointOutbox
from testing_agent_ai_worker.worker.dispatcher import WorkerTaskDispatcherExecutor
from testing_agent_ai_worker.worker.lifecycle import WorkerLifecycle
from testing_agent_ai_worker.worker.loop import run_worker_loop
from testing_agent_ai_worker.worker.outbox import ResultOutbox
from testing_agent_ai_worker.worker.poller import TaskPoller
from testing_agent_ai_worker.worker.runner import WorkerRunner


def build_task_poller(settings: Settings) -> TaskPoller:
    """组装任务获取链路。"""

    if not settings.platform.base_url:
        raise ValueError("platform.base_url is required")

    client = PlatformHttpClient(
        base_url=settings.platform.base_url,
        worker_token=settings.platform.worker_token,
        timeout_seconds=settings.platform.request_timeout_seconds,
    )
    task_source = HttpClaimTaskSource(
        client=client,
        claim_path=settings.platform.task_claim_path,
        snapshot_path_template=settings.platform.task_snapshot_path,
        llm_credentials_path_template=settings.platform.task_llm_credentials_path,
        worker_id=settings.worker.worker_id,
        capabilities=(MATCH_CAPABILITY, CONTEXT_VERSION, CAPTURE_CAPABILITY)
        if os.getenv("TESTING_AGENT_API_MATCH_CAPABILITIES") == "1"
        else (),
    )
    return TaskPoller(task_source)


def build_task_runner(
    settings: Settings,
    *,
    client: PlatformHttpClient | None = None,
) -> WorkerRunner:
    """组装任务执行链路。"""

    resolved_client = client or PlatformHttpClient(
        base_url=settings.platform.base_url,
        worker_token=settings.platform.worker_token,
        timeout_seconds=settings.platform.request_timeout_seconds,
    )
    result_sink = HttpResultSink(
        client=resolved_client,
        worker_id=settings.worker.worker_id,
        started_path_template=settings.platform.task_started_path,
        heartbeat_path_template=settings.platform.task_heartbeat_path,
        progress_path_template=settings.platform.task_progress_path,
        completed_path_template=settings.platform.task_completed_path,
    )
    log_dir = Path(settings.logging.dir)
    results = ResultOutbox(
        log_dir / "result-outbox",
        worker_id=result_sink.worker_id,
        platform_url=resolved_client.base_url,
        completed_path=result_sink.completed_path_template,
        workspaces=resolve_runtime_paths(settings.agent.active).workspaces_dir,
    )
    return WorkerRunner(
        executor=WorkerTaskDispatcherExecutor(
            skill_preparer=SkillPreparer(
                resolved_client, settings.agent.active, settings.worker.worker_id
            ),
            perf_executor=PerfGenerationExecutor(
                agent_config=settings.agent.active,
                client=resolved_client,
                checkout_config=settings.ui_generation,
                attachment_downloader=PlatformRevisionAttachmentDownloader(
                    resolved_client, settings.worker.worker_id
                ),
            ),
            api_executor=ApiCaseExecutor(
                agent_config=settings.agent.active,
                attachment_downloader=PlatformRevisionAttachmentDownloader(
                    resolved_client, settings.worker.worker_id
                ),
            ),
            api_match_executor=ApiInterfaceMatchExecutor(agent_config=settings.agent.active),
            functional_executor=FunctionalCaseExecutor(
                agent_config=settings.agent.active,
                point_draft_concurrency=settings.worker.point_draft_concurrency,
                detailed_case_concurrency=settings.worker.detailed_case_concurrency,
                review_concurrency=settings.worker.traceable_review_concurrency,
                review_limiter=threading.BoundedSemaphore(
                    settings.worker.traceable_review_global_concurrency
                ),
                attachment_downloader=PlatformRevisionAttachmentDownloader(
                    resolved_client, settings.worker.worker_id
                ),
            ),
            requirement_executor=RequirementAnalysisExecutor(
                agent_config=settings.agent.active,
                source_downloader=PlatformRequirementSourceDownloader(
                    resolved_client, settings.worker.worker_id
                ),
                attachment_downloader=PlatformRevisionAttachmentDownloader(
                    resolved_client, settings.worker.worker_id
                ),
            ),
            test_report_executor=TestReportExecutor(
                agent_config=settings.agent.active,
            ),
            ui_executor=UiCaseExecutor(
                agent_config=settings.agent.active,
                ui_generation_config=settings.ui_generation,
                client=resolved_client,
            ),
            code_risk_executor=CodeRiskAnalysisExecutor(
                agent_config=settings.agent.active,
                code_risk_config=settings.code_risk_analysis,
                client=resolved_client,
            ),
            repository_profile_executor=RepositoryProfileExecutor(
                agent_config=settings.agent.active,
                profile_config=settings.repository_profile,
                client=resolved_client,
            ),
            case_visualization_executor=CaseVisualizationExecutor(
                agent_config=settings.agent.active
            ),
            test_order_graph_executor=TestOrderGraphExecutor(
                agent_config=settings.agent.active,
            ),
        ),
        result_sink=result_sink,
        lifecycle=WorkerLifecycle(
            poll_interval_seconds=settings.worker.poll_interval_seconds,
            heartbeat_interval_seconds=settings.worker.heartbeat_interval_seconds,
            run_once=settings.worker.run_once,
        ),
        outbox=results,
        checkpoint_outbox=CheckpointOutbox(
            log_dir / "checkpoint-outbox",
            worker_id=result_sink.worker_id,
            client=resolved_client,
            progress_path=result_sink.progress_path_template,
            results=results,
        ),
    )


def run_poll_once(
    *,
    settings: Settings | None = None,
    config_path: str | Path | None = None,
    poller: TaskPoller | None = None,
    printer: Callable[[str], None] = print,
) -> int:
    """执行一次 claim/snapshot 轮询，主要用于本地调试平台取任务链路。"""

    resolved_settings = settings or load_settings(config_path)
    resolved_poller = poller or build_task_poller(resolved_settings)

    task = resolved_poller.poll()
    if task is None:
        printer("no task claimed")
        return 0

    printer(
        "claimed task "
        f"{task.task_id} "
        f"type={task.task_type} "
        f"project={task.project_id} "
        f"sprint={task.sprint_id} "
        f"requirement={task.requirement_id}"
    )
    if task.credential_error:
        printer(f"llm credentials unavailable: {task.credential_error}")
    return 0


def run_worker(
    *,
    settings: Settings | None = None,
    config_path: str | Path | None = None,
    poller: TaskPoller | None = None,
    task_runner: WorkerRunner | None = None,
    printer: Callable[[str], None] = print,
    sleep: Callable[[int], None] | None = None,
    logger: logging.Logger | None = None,
    max_iterations: int | None = None,
) -> int:
    """运行 worker 主循环。"""

    resolved_settings = settings or load_settings(config_path)
    apply_environment(resolved_settings.agent.active)
    migrate_legacy_sessions(resolved_settings.agent.active)
    _sweep_task_artifacts(resolved_settings)
    sweep_task_configs(resolve_runtime_paths(resolved_settings.agent.active).temp_configs_dir)
    resolved_poller = poller or build_task_poller(resolved_settings)
    resolved_task_runner = task_runner or build_task_runner(resolved_settings)
    outbox = getattr(resolved_task_runner, "outbox", None)
    _sweep_outbox(outbox)
    resolved_logger = logger or logging.getLogger("testing_agent_ai_worker")
    maintenance_stop = threading.Event()
    first_recovery_done = threading.Event()
    maintenance = threading.Thread(
        target=_recover_outbox_periodically,
        args=(resolved_task_runner, maintenance_stop, first_recovery_done),
        name="result-outbox",
        daemon=True,
    )
    maintenance.start()
    checkpoint_outbox = getattr(resolved_task_runner, "checkpoint_outbox", None)
    first_checkpoint_recovery_done = threading.Event()
    if checkpoint_outbox is not None:
        threading.Thread(
            target=_recover_checkpoints,
            args=(checkpoint_outbox, maintenance_stop, first_checkpoint_recovery_done),
            name="checkpoint-outbox",
            daemon=True,
        ).start()
    artifact_cleanup = threading.Thread(
        target=_sweep_task_artifacts_periodically,
        args=(resolved_settings, maintenance_stop, outbox),
        name="task-artifact-cleanup",
        daemon=True,
    )
    artifact_cleanup.start()

    max_concurrent_tasks = max(1, resolved_settings.worker.max_concurrent_tasks)
    free_slots = threading.Semaphore(max_concurrent_tasks)
    task_pool = ThreadPoolExecutor(
        max_workers=max_concurrent_tasks, thread_name_prefix="task-worker"
    )

    try:
        return run_worker_loop(
            settings=resolved_settings,
            run_iteration=lambda: _run_worker_iteration(
                poller=resolved_poller,
                task_runner=resolved_task_runner,
                printer=printer,
                task_pool=task_pool,
                free_slots=free_slots,
            ),
            sleep=sleep or time.sleep,
            logger=resolved_logger,
            max_iterations=max_iterations,
        )
    except KeyboardInterrupt:
        resolved_logger.info("Worker 收到停止信号，停止领取新任务并等待在途任务完成")
        return 0
    finally:
        # 正常退出及第一次 Ctrl+C 都排空在途任务；SIGTERM 直接终止进程。
        task_pool.shutdown(wait=True)
        if resolved_settings.worker.run_once:
            recovery_timeout = resolved_settings.platform.request_timeout_seconds + 1
            first_recovery_done.wait(recovery_timeout)
            if checkpoint_outbox is not None:
                first_checkpoint_recovery_done.wait(recovery_timeout)
            if isinstance(outbox, ResultOutbox) and not outbox.wait_for_recovery(recovery_timeout):
                resolved_logger.warning("result outbox still awaiting a delivery attempt")
        maintenance_stop.set()


def _recover_outbox_periodically(
    task_runner: WorkerRunner, stop: threading.Event, first_done: threading.Event
) -> None:
    recover = getattr(task_runner, "recover_outbox", None)
    if recover is None:
        first_done.set()
        return
    outbox = getattr(task_runner, "outbox", None)
    while not stop.is_set():
        try:
            recover(stopped=stop.is_set)
        except Exception as exc:
            logging.getLogger(__name__).error(
                "result outbox maintenance failed: error_type=%s\n%s",
                type(exc).__name__,
                safe_traceback(exc),
            )
        finally:
            first_done.set()
        if isinstance(outbox, ResultOutbox):
            outbox.wait_for_save(1)
        else:
            stop.wait(1)


def _recover_checkpoints(
    outbox: CheckpointOutbox, stop: threading.Event, first_done: threading.Event
) -> None:
    next_sweep = 0.0
    while not stop.is_set():
        if time.monotonic() >= next_sweep:
            next_sweep = time.monotonic() + 60
            _sweep_outbox(outbox)
        try:
            outbox.recover(stopped=stop.is_set)
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "checkpoint outbox maintenance failed: error_type=%s", type(exc).__name__
            )
        finally:
            first_done.set()
        stop.wait(1)


def _sweep_task_artifacts_periodically(
    settings: Settings, stop: threading.Event, outbox: ResultOutbox | None = None
) -> None:
    while not stop.wait(60):
        _sweep_task_artifacts(settings)
        _sweep_outbox(outbox)


def _sweep_task_artifacts(settings: Settings) -> None:
    try:
        sweep_task_artifacts(settings.agent.active)
    except OSError as exc:
        logging.getLogger(__name__).warning(
            "artifact sweep failed: error_type=%s", type(exc).__name__
        )


def _sweep_outbox(outbox: ResultOutbox | CheckpointOutbox | None) -> None:
    if outbox is not None:
        try:
            outbox.sweep()
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "outbox sweep failed: error_type=%s", type(exc).__name__
            )


def _run_worker_iteration(
    *,
    poller: TaskPoller,
    task_runner: WorkerRunner,
    printer: Callable[[str], None],
    task_pool: ThreadPoolExecutor,
    free_slots: threading.Semaphore,
) -> bool:
    """执行单轮 worker 迭代,返回本轮是否认领到任务。认领后提交即返回。"""

    if not free_slots.acquire(blocking=False):
        printer("worker at max concurrency, waiting for a free slot")
        return False

    try:
        task = poller.poll()
    except Exception:
        free_slots.release()
        raise

    if task is None:
        free_slots.release()
        printer("no task claimed")
        return False

    printer(
        "claimed task "
        f"{task.task_id} "
        f"type={task.task_type} "
        f"project={task.project_id} "
        f"sprint={task.sprint_id} "
        f"requirement={task.requirement_id}"
    )
    try:
        future = task_pool.submit(task_runner.process_task, task)
    except Exception:
        free_slots.release()
        raise

    def _release_slot(completed_future) -> None:
        try:
            if completed_future.cancelled():
                return
            error = completed_future.exception()
            if error is not None:
                logging.getLogger(__name__).error(
                    "task worker failed: task_id=%s attempt_id=%s error_type=%s\n%s",
                    task.task_id,
                    task.attempt_id,
                    type(error).__name__,
                    safe_traceback(error),
                )
        finally:
            free_slots.release()

    future.add_done_callback(_release_slot)
    return True
