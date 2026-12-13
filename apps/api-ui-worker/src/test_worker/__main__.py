"""
主入口模块
支持 poll 和 once 两种模式
"""

from __future__ import annotations

import asyncio
import json
import signal
import sys
from pathlib import Path

from .api.case_runner import ApiCaseRunner
from .api.collection_runner import ApiCollectionRunner
from .contracts.parsing import parse_snapshot_response
from .contracts.types import UiCaseRunResult, UiSuiteRunResult, WorkerConfig
from .control_plane.client import ControlPlaneClient
from .core import logger
from .core.config import load_config
from .health import HealthServer, health_port_from_env
from .ui.case_runner import UiCaseRunner
from .ui.suite_runner import UiSuiteRunner


async def _run_once(
    snapshot_file: str,
    case_runner: UiCaseRunner,
    suite_runner: UiSuiteRunner,
) -> None:
    """
    执行 once 模式

    Args:
        snapshot_file: 快照文件路径
        case_runner: 用例运行器
        suite_runner: 测试集运行器

    Raises:
        ValueError: 快照文件为空或内容无效时抛出
    """
    if not snapshot_file:
        raise ValueError("once 模式缺少 config.toml 中的 [once].snapshot_file")

    # 读取快照文件
    content = Path(snapshot_file).resolve().read_text(encoding="utf-8")
    parsed = json.loads(content)

    if not isinstance(parsed, dict) or not parsed:
        raise ValueError("once 模式快照缺少可执行内容")
    if "taskType" not in parsed:
        if "items" in parsed:
            if "collectionRunId" in parsed:
                parsed = {"taskType": "api_collection_run", "collectionRun": parsed}
            else:
                parsed = {"taskType": "suite_run", "suiteRun": parsed}
        elif "request" in parsed and "caseId" in parsed:
            parsed = {"taskType": "api_case_debug", "caseRun": parsed}
        else:
            parsed = {"taskType": "case_debug", "caseRun": parsed}

    kind = parsed["taskType"]
    if kind in ("api_case_debug", "api_collection_run"):
        collection = kind == "api_collection_run"
        payload = parsed.get("collectionRun" if collection else "caseRun")
        if not isinstance(payload, dict) or not payload:
            raise ValueError("once 模式快照缺少可执行内容")
        runner = (
            ApiCollectionRunner(_NoopControlPlaneClient())
            if collection
            else ApiCaseRunner()
        )
        result = await runner.run(payload)
        label = "api collection" if collection else "api case"
        summary = {key: result.get(key) for key in ("taskId", "status", "success")}
    else:
        ui_result: UiCaseRunResult | UiSuiteRunResult
        snapshot = parse_snapshot_response(parsed)
        if snapshot.suite_run:
            ui_result = await suite_runner.run(snapshot.suite_run)
            label = "suite"
        elif snapshot.case_run:
            ui_result = await case_runner.run(snapshot.case_run)
            label = "case"
        else:
            raise ValueError("once 模式快照缺少可执行内容")
        summary = {
            "taskId": ui_result.task_id,
            "status": ui_result.status,
            "success": ui_result.success,
        }
    logger.info(f"once mode {label} result", summary)


async def _run_poll(config: WorkerConfig) -> None:
    """
    执行 poll 模式

    Args:
        config: 工作配置

    Raises:
        ValueError: 缺少控制面地址时抛出
    """
    if not config.control_plane_base_url:
        raise ValueError("poll 模式缺少 config.toml 中的 [control_plane].base_url")

    # 创建客户端和运行器
    control_plane_client = ControlPlaneClient(config)
    case_runner = UiCaseRunner(config, control_plane_client)
    suite_runner = UiSuiteRunner(config, control_plane_client)

    # 创建轮询器
    from .poller.task_poller import TaskPoller

    poller = TaskPoller(config, control_plane_client, case_runner, suite_runner)

    # 开始轮询
    await poller.start()


async def _main() -> None:
    """主函数"""
    config = load_config()
    if config.mode == "once":
        await _run_once(
            config.snapshot_file, UiCaseRunner(config), UiSuiteRunner(config)
        )
        return

    await _run_poll(config)


async def _run_with_shutdown_signals() -> None:
    """Run the worker and translate process signals into async cancellation."""
    loop = asyncio.get_running_loop()
    worker_task = asyncio.create_task(_main(), name="test-worker")
    shutdown_signal: signal.Signals | None = None
    registered_signals: list[signal.Signals] = []

    def request_shutdown(received_signal: signal.Signals) -> None:
        nonlocal shutdown_signal
        if shutdown_signal is not None or worker_task.done():
            return
        shutdown_signal = received_signal
        logger.info(
            "test worker shutdown requested",
            {
                "signal": received_signal.name,
            },
        )
        worker_task.cancel()

    for handled_signal in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(
                handled_signal,
                request_shutdown,
                handled_signal,
            )
            registered_signals.append(handled_signal)
        except (NotImplementedError, RuntimeError):
            # Windows event loops do not support add_signal_handler. There,
            # asyncio.run and the KeyboardInterrupt fallback handle Ctrl+C.
            continue

    try:
        await worker_task
    except asyncio.CancelledError:
        if shutdown_signal is None:
            raise
        logger.info(
            "test worker shutdown completed",
            {
                "signal": shutdown_signal.name,
            },
        )
    finally:
        for handled_signal in registered_signals:
            loop.remove_signal_handler(handled_signal)


def main() -> None:
    """入口函数"""
    # 本地开发不注入探针端口，此时不启动 health server。
    health_port = health_port_from_env()
    health_server = HealthServer(port=health_port) if health_port is not None else None
    if health_server is not None:
        health_server.start()
    try:
        asyncio.run(_run_with_shutdown_signals())
    except KeyboardInterrupt:
        logger.info("test worker interrupted by user")
    except Exception as e:
        logger.error("test worker process fatal error", {"error": str(e)})
        sys.exit(1)
    finally:
        if health_server is not None:
            health_server.stop()


class _NoopControlPlaneClient:
    """No-op client for collection once mode."""

    def report_api_collection_item_started(
        self, task_id: str, item_id: str, payload: dict
    ) -> None:
        return None

    def report_api_collection_item_completed(
        self, task_id: str, item_id: str, payload: dict
    ) -> None:
        return None


if __name__ == "__main__":
    main()
