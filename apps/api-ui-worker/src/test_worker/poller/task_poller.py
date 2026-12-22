"""
任务轮询器模块
轮询领取待执行任务
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any, Literal, TypeVar

from ..api.case_runner import ApiCaseRunner
from ..api.collection_runner import ApiCollectionRunner
from ..contracts.parsing import parse_ui_task
from ..contracts.types import (
    UiCaseRunResult,
    UiSuiteRunResult,
    UiTaskHeartbeatPayload,
    UiTaskStartedPayload,
    UiWorkerTask,
    WorkerConfig,
)
from ..control_plane.client import (
    ClaimedTask,
    ControlPlaneClient,
    ControlPlaneRequestError,
    ExecutionLeaseLost,
    lease_rejection_status,
    raise_if_lease_lost,
)
from ..core import logger
from ..core.reporting import (
    ReportAttempt,
    ReportDeliveryError,
    current_attempt,
    deliver,
    now_iso,
)
from ..ui.case_runner import UiCaseRunner
from ..ui.suite_runner import UiSuiteRunner
from .task_notifications import listen_for_tasks, publish_worker_presence, wait_for_task


def _fallback_wait_seconds(interval_ms: int) -> float:
    """Spread idle checks without delaying event-driven wakeups."""
    return interval_ms / 1000 * random.uniform(0.9, 1.1)


def _error_fields(error: Exception) -> dict[str, Any]:
    """Log fields that cannot carry request or page content.

    A control-plane error has a fixed, body-free message. Anything else is
    recorded by its type only.
    """
    if isinstance(error, ControlPlaneRequestError):
        return {
            "errorType": "ControlPlaneRequestError",
            "statusCode": error.status_code,
            "error": str(error),
        }
    return {"errorType": type(error).__name__}


_Result = TypeVar("_Result")


async def _through_lease(request: Callable[[], Awaitable[_Result]]) -> _Result:
    """Apply the lease rejection policy to a control-plane request.

    A refusal that ends the lease is reported as ``ExecutionLeaseLost``, so the
    caller drops the task instead of reporting it as an execution error.
    """
    try:
        return await request()
    except ControlPlaneRequestError as error:
        raise_if_lease_lost(error)
        raise


DEFAULT_LEASE_SECONDS = 30.0


class TaskLease:
    """Local lease deadline; heartbeat success renews it, rejection ends it."""

    def __init__(
        self, lease_seconds: float, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.lease_seconds = max(0.01, float(lease_seconds))
        self._clock = clock
        self._deadline = clock() + self.lease_seconds
        self.renewed = asyncio.Event()
        self.lost = False
        self.finishing = False

    def request_started(self) -> float:
        return self._clock()

    def renew(self, started: float) -> None:
        if self.is_expired():
            self.expire()
            return
        self._deadline = started + self.lease_seconds
        self.renewed.set()

    def expire(self) -> None:
        self.lost = True
        self.renewed.set()

    def remaining_seconds(self) -> float:
        return max(0.0, self._deadline - self._clock())

    def is_expired(self) -> bool:
        return self.lost or self.remaining_seconds() <= 0

    def snapshot_window(self) -> Callable[[], float]:
        deadline = self._deadline

        def remaining() -> float:
            return 0.0 if self.lost else max(0.0, deadline - self._clock())

        return remaining


async def _read_snapshot(
    read: Callable[
        [str, dict[str, str], Callable[[], float], Callable[[], None]],
        Awaitable[_Result],
    ],
    task_id: str,
    headers: dict[str, str] | None,
    remaining_seconds: Callable[[], float],
    heartbeat: asyncio.Task[None],
    lease: TaskLease,
) -> _Result:
    owner = asyncio.current_task()

    def read_budget() -> float:
        # A ready retry can run before the owner has propagated its cancellation.
        if owner is not None and owner.cancelling():
            raise asyncio.CancelledError()
        return remaining_seconds()

    async def load() -> _Result:
        try:
            return await _through_lease(
                lambda: read(task_id, headers or {}, read_budget, lease.expire)
            )
        except ExecutionLeaseLost:
            lease.expire()
            raise

    if read_budget() <= 0:
        lease.expire()
        raise ExecutionLeaseLost()
    loading = asyncio.create_task(load())
    try:
        done, _ = await asyncio.wait(
            (loading, heartbeat), return_when=asyncio.FIRST_COMPLETED
        )
        if heartbeat in done:
            await heartbeat
            lease.expire()
            raise ExecutionLeaseLost()
        snapshot = await loading
    finally:
        loading.cancel()
        await asyncio.gather(loading, return_exceptions=True)
    if read_budget() <= 0:
        lease.expire()
        raise ExecutionLeaseLost()
    return snapshot


class UserStopped(Exception):
    """A user requested cancellation of the current task."""


class TaskPoller:
    """任务轮询器类"""

    def __init__(
        self,
        config: WorkerConfig,
        control_plane_client: ControlPlaneClient,
        case_runner: UiCaseRunner,
        suite_runner: UiSuiteRunner,
    ) -> None:
        """
        初始化任务轮询器

        Args:
            config: 工作配置
            control_plane_client: 控制面客户端
            case_runner: 用例运行器
            suite_runner: 测试集运行器
        """
        self._config = config
        self._busy = asyncio.Event()
        self._presence_refresh = asyncio.Event()
        self._control_plane_client = control_plane_client
        self._case_runner = case_runner
        self._suite_runner = suite_runner
        self._api_case_runner = ApiCaseRunner(control_plane_client)
        self._api_collection_runner = ApiCollectionRunner(
            control_plane_client, self._api_case_runner
        )

    async def start(self) -> None:
        """开始轮询任务"""
        logger.info(
            "test worker poller started",
            {
                "workerId": self._config.worker_id,
                "mode": self._config.mode,
                "pollIntervalMs": self._config.poll_interval_ms,
            },
        )

        wake = asyncio.Event()
        redis_url = getattr(self._config, "redis_url", "")
        listener = (
            asyncio.create_task(listen_for_tasks(redis_url, wake))
            if redis_url
            else None
        )
        presence = (
            asyncio.create_task(
                publish_worker_presence(
                    redis_url,
                    self._config.worker_id,
                    self._busy,
                    self._presence_refresh,
                )
            )
            if redis_url
            else None
        )
        try:
            await self._poll(wake)
        finally:
            for background in (listener, presence):
                if background is not None:
                    background.cancel()
                    with suppress(asyncio.CancelledError):
                        await background

    async def _run_claimed(self, domain: str, claim: ClaimedTask) -> None:
        self._busy.set()
        self._presence_refresh.set()
        try:
            if domain == "api":
                await self._handle_api_task(claim.payload, claim.snapshot_headers)
            elif domain == "ui":
                await self._handle_task(
                    parse_ui_task(claim.payload), claim.snapshot_headers
                )
            else:
                raise ValueError("invalid claimed task domain")
        finally:
            self._busy.clear()
            self._presence_refresh.set()

    async def _poll(self, wake: asyncio.Event) -> None:
        # One claimed task at a time bounds browser/HTTP resource usage. Alternate
        # the first queue checked so continuous UI traffic cannot starve API runs.
        api_first = False
        while True:
            try:
                # Clear before checking queues so a concurrent notification is not lost.
                wake.clear()
                queues: tuple[str, ...] = ("api", "ui") if api_first else ("ui", "api")
                claimed = False
                claim = await asyncio.to_thread(
                    self._control_plane_client.claim_next_task
                )
                if claim is not NotImplemented:
                    if claim:
                        claimed = True
                        await self._run_claimed(claim.payload.get("domain", ""), claim)
                    queues = ()
                for queue in queues:
                    if queue == "api":
                        api_task = await asyncio.to_thread(
                            self._control_plane_client.claim_api_task
                        )
                        if not api_task:
                            continue
                        api_first = False
                        claimed = True
                        await self._run_claimed("api", api_task)
                    else:
                        ui_task = await asyncio.to_thread(
                            self._control_plane_client.claim_task
                        )
                        if not ui_task:
                            continue
                        api_first = True
                        claimed = True
                        await self._run_claimed("ui", ui_task)
                    break
                if not claimed:
                    await wait_for_task(
                        getattr(self._config, "redis_url", ""),
                        wake,
                        timeout=_fallback_wait_seconds(self._config.poll_interval_ms),
                    )
            except Exception as e:
                logger.error("poll loop error", _error_fields(e))
                await asyncio.sleep(
                    _fallback_wait_seconds(self._config.poll_interval_ms)
                )

    async def _wait_for_stop(self, domain: str, task_id: str) -> None:
        wake = asyncio.Event()
        redis_url = getattr(self._config, "redis_url", "")
        listener = (
            asyncio.create_task(
                listen_for_tasks(redis_url, wake, f"mtx:api-ui:control:{task_id}")
            )
            if redis_url
            else None
        )
        try:
            while True:
                wake.clear()
                try:
                    if await asyncio.to_thread(
                        self._control_plane_client.task_stop_requested, domain, task_id
                    ):
                        return
                except Exception as error:
                    # A refused check means the lease is gone: stop asking, the
                    # execution is canceled through the local lease.
                    raise_if_lease_lost(error)
                    logger.warn("task stop check unavailable", {"taskId": task_id})
                try:
                    await asyncio.wait_for(wake.wait(), timeout=10)
                except TimeoutError:
                    pass
        finally:
            if listener:
                listener.cancel()
                with suppress(asyncio.CancelledError):
                    await listener

    async def _run_until_stopped(
        self,
        domain: str,
        task_id: str,
        operation: Callable[[], Awaitable[_Result]],
        lease: TaskLease | None = None,
    ) -> _Result:
        owner = asyncio.current_task()

        def check_authority() -> None:
            if owner is not None and owner.cancelling():
                raise asyncio.CancelledError()
            if lease is not None and lease.is_expired():
                raise ExecutionLeaseLost()

        async def run() -> _Result:
            check_authority()
            return await operation()

        stopping = asyncio.create_task(self._wait_for_stop(domain, task_id))
        lease_loss = (
            asyncio.create_task(self._wait_for_lease_loss(lease, task_id))
            if lease is not None
            else None
        )
        running = asyncio.create_task(run())
        tasks = {running, stopping}
        if lease_loss is not None:
            tasks.add(lease_loss)
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            if lease_loss is not None and lease_loss in done:
                await lease_loss
            if stopping in done:
                await stopping
                running.cancel()
                with suppress(asyncio.CancelledError):
                    await running
                raise UserStopped()
            result = await running
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        check_authority()
        return result

    async def _wait_for_lease_loss(self, lease: TaskLease, task_id: str) -> None:
        while not lease.is_expired():
            remaining = lease.remaining_seconds()
            if remaining <= 0:
                break
            lease.renewed.clear()
            if lease.is_expired():
                break
            try:
                await asyncio.wait_for(lease.renewed.wait(), timeout=remaining)
            except TimeoutError:
                break
        if not lease.lost:
            logger.warn("task lease window expired", {"taskId": task_id})
        lease.expire()
        raise ExecutionLeaseLost()

    async def _report_completion(
        self, domain: str, task_id: str, result, lease: TaskLease
    ) -> None:
        if lease.is_expired():
            raise ExecutionLeaseLost()
        lease.finishing = True
        try:
            # The execution already finished. A failed report is not an execution
            # failure and must not synthesize a second error result.
            callback = (
                self._control_plane_client.report_task_completed
                if domain == "ui"
                else self._control_plane_client.report_api_task_completed
            )

            def report() -> None:
                if lease.is_expired():
                    raise ExecutionLeaseLost()
                callback(task_id, result)

            delivery = asyncio.create_task(deliver(task_id, report))
            lease_loss = asyncio.create_task(self._wait_for_lease_loss(lease, task_id))
            try:
                done, _ = await asyncio.wait(
                    {delivery, lease_loss}, return_when=asyncio.FIRST_COMPLETED
                )
                if lease_loss in done:
                    await lease_loss
                await delivery
            except ReportDeliveryError as error:
                if isinstance(error.__cause__, ExecutionLeaseLost):
                    raise error.__cause__ from None
                raise
            finally:
                delivery.cancel()
                lease_loss.cancel()
                await asyncio.gather(delivery, lease_loss, return_exceptions=True)
        finally:
            lease.finishing = False

    @staticmethod
    def _log_lease_lost(domain: str, task_id: str, error: ExecutionLeaseLost) -> None:
        logger.warn(
            f"{domain} execution lease lost",
            {"taskId": task_id, "statusCode": error.status_code},
        )

    @staticmethod
    def _log_report_delivery_failure(
        domain: str,
        task_id: str,
        task_type: str,
        error: ReportDeliveryError,
    ) -> None:
        logger.error(
            f"{domain} task result delivery failed",
            {
                "taskId": task_id,
                "taskType": task_type,
                "errorType": error.error_type,
                "statusCode": error.status_code,
            },
        )

    async def _handle_task(
        self, task: UiWorkerTask, snapshot_headers: dict[str, str] | None = None
    ) -> None:
        """
        处理任务

        Args:
            task: 工作任务
        """
        logger.info(
            "task claimed",
            {
                "taskId": task.task_id,
                "taskType": task.task_type,
                "runId": task.run_id,
            },
        )

        lease = TaskLease(
            task.lease_seconds if task.lease_seconds > 0 else DEFAULT_LEASE_SECONDS
        )
        snapshot_window = lease.snapshot_window()
        started = lease.request_started()
        try:
            # 上报任务开始
            await _through_lease(
                lambda: asyncio.to_thread(
                    self._control_plane_client.report_task_started,
                    task.task_id,
                    UiTaskStartedPayload(
                        worker_id=self._config.worker_id,
                        started_at=now_iso(),
                    ),
                )
            )
        except ExecutionLeaseLost as error:
            # Stopped or reclaimed between claim and start: nothing has run.
            self._log_lease_lost("ui", task.task_id, error)
            return
        lease.renew(started)

        # 启动心跳定时器
        heartbeat_task = asyncio.create_task(
            self._heartbeat_loop("ui", task.task_id, lease)
        )
        attempt = ReportAttempt(task.task_id, lease.is_expired, snapshot_headers)
        token = current_attempt.set(attempt)

        try:
            # 获取任务快照
            snapshot = await _read_snapshot(
                self._control_plane_client.get_task_snapshot,
                task.task_id,
                snapshot_headers,
                snapshot_window,
                heartbeat_task,
                lease,
            )
            logger.info(
                "ui task snapshot loaded",
                {
                    "taskId": task.task_id,
                    "taskType": task.task_type,
                },
            )

            result: UiCaseRunResult | UiSuiteRunResult
            if task.task_type == "case_debug":
                case_run = snapshot.case_run
                if not case_run:
                    raise ValueError(f"task {task.task_id} 缺少 case_run 快照")
                result = await self._run_until_stopped(
                    "ui",
                    task.task_id,
                    lambda: self._case_runner.run(case_run),
                    lease=lease,
                )
            elif task.task_type == "suite_run":
                suite_run = snapshot.suite_run
                if not suite_run:
                    raise ValueError(f"task {task.task_id} 缺少 suite_run 快照")
                result = await self._run_until_stopped(
                    "ui",
                    task.task_id,
                    lambda: self._suite_runner.run(suite_run),
                    lease=lease,
                )
            else:
                raise ValueError(f"未知任务类型: {task.task_type}")

            # 上报任务完成；回传失败不等于执行失败，不合成 error 结果。
            try:
                await self._report_completion("ui", task.task_id, result, lease)
            except ReportDeliveryError as error:
                self._log_report_delivery_failure(
                    "ui", task.task_id, task.task_type, error
                )
                return
            logger.info(
                "task completed",
                {
                    "taskId": task.task_id,
                    "status": result.status,
                    "success": result.success,
                    "taskType": task.task_type,
                },
            )

        except ReportDeliveryError as error:
            # An item result or the final result could not be delivered.
            self._log_report_delivery_failure("ui", task.task_id, task.task_type, error)
            return
        except UserStopped:
            await self._report_task_error(
                task, "用户已停止运行", lease=lease, status="canceled"
            )
        except ExecutionLeaseLost as error:
            self._log_lease_lost("ui", task.task_id, error)
        except asyncio.CancelledError:
            logger.warn(
                "task canceled during worker shutdown",
                {
                    "taskId": task.task_id,
                    "taskType": task.task_type,
                },
            )
            await self._report_task_error(
                task, "worker shutting down", lease=lease, status="canceled"
            )
            raise
        except Exception as e:
            current = asyncio.current_task()
            if current is not None and current.cancelling():
                logger.warn(
                    "task canceled during worker shutdown",
                    {
                        "taskId": task.task_id,
                        "taskType": task.task_type,
                        **_error_fields(e),
                    },
                )
                await self._report_task_error(
                    task, "worker shutting down", lease=lease, status="canceled"
                )
                raise asyncio.CancelledError() from e
            logger.error(
                "task execution error",
                {
                    "taskId": task.task_id,
                    "taskType": task.task_type,
                    **_error_fields(e),
                },
            )

            # 上报错误
            await self._report_task_error(task, str(e), lease=lease)

        finally:
            attempt.close()
            current_attempt.reset(token)
            lease.expire()
            # 取消心跳定时器
            heartbeat_task.cancel()
            try:
                await heartbeat_task
            except asyncio.CancelledError:
                pass

    async def _heartbeat_loop(
        self, domain: Literal["api", "ui"], task_id: str, lease: TaskLease
    ) -> None:
        prefix = "api " if domain == "api" else ""
        while True:
            try:
                await asyncio.sleep(
                    min(
                        self._config.heartbeat_interval_ms / 1000,
                        lease.lease_seconds / 3,
                    )
                )
                if lease.finishing or lease.is_expired():
                    break
                started = lease.request_started()
                if domain == "api":
                    await asyncio.to_thread(
                        self._control_plane_client.report_api_task_heartbeat,
                        task_id,
                        now_iso(),
                    )
                else:
                    await asyncio.to_thread(
                        self._control_plane_client.report_task_heartbeat,
                        task_id,
                        UiTaskHeartbeatPayload(
                            worker_id=self._config.worker_id, heartbeat_at=now_iso()
                        ),
                    )
                lease.renew(started)
            except asyncio.CancelledError:
                break
            except Exception as e:
                rejected = lease_rejection_status(e)
                if rejected is None:
                    logger.warn(
                        f"{prefix}heartbeat error",
                        {"taskId": task_id, **_error_fields(e)},
                    )
                else:
                    lease.expire()
                    if not lease.finishing:
                        logger.warn(
                            f"{prefix}task lease rejected",
                            {"taskId": task_id, "statusCode": rejected},
                        )
                    break

    async def _report_task_error(
        self,
        task: UiWorkerTask,
        error_message: str,
        *,
        lease: TaskLease,
        status: Literal["error", "canceled"] = "error",
    ) -> None:
        """
        上报任务错误

        Args:
            task: 工作任务
            error_message: 错误消息
        """
        if lease.is_expired():
            return
        try:
            result: UiCaseRunResult | UiSuiteRunResult
            if task.task_type == "suite_run":
                result = UiSuiteRunResult(
                    task_id=task.task_id,
                    run_id=task.run_id,
                    status=status,
                    success=False,
                    started_at=now_iso(),
                    finished_at=now_iso(),
                    duration_ms=0,
                    error_message=error_message,
                )
            else:
                result = UiCaseRunResult(
                    task_id=task.task_id,
                    run_id=task.run_id,
                    case_id=task.case_id,
                    status=status,
                    success=False,
                    started_at=now_iso(),
                    finished_at=now_iso(),
                    duration_ms=0,
                    error_message=error_message,
                    step_results=[],
                )
            await self._report_completion("ui", task.task_id, result, lease)
        except ExecutionLeaseLost:
            return
        except Exception as e:
            logger.error(
                "report task error failed",
                {"taskId": task.task_id, **_error_fields(e)},
            )

    async def _handle_api_task(
        self, task: dict, snapshot_headers: dict[str, str] | None = None
    ) -> None:
        """处理 API 任务。"""
        task_id = task.get("taskId", "")
        task_type = task.get("taskType", "")
        logger.info(
            "api task claimed",
            {
                "taskId": task_id,
                "taskType": task_type,
                "runId": task.get("runId", ""),
            },
        )

        started_at = now_iso()
        lease = TaskLease(task.get("leaseSeconds", 0) or DEFAULT_LEASE_SECONDS)
        snapshot_window = lease.snapshot_window()
        started = lease.request_started()
        try:
            await _through_lease(
                lambda: asyncio.to_thread(
                    self._control_plane_client.report_api_task_started,
                    task_id,
                    started_at,
                )
            )
        except ExecutionLeaseLost as error:
            # Stopped or reclaimed between claim and start: nothing has run.
            self._log_lease_lost("api", task_id, error)
            return
        lease.renew(started)
        heartbeat_task = asyncio.create_task(
            self._heartbeat_loop("api", task_id, lease)
        )
        attempt = ReportAttempt(task_id, lease.is_expired, snapshot_headers)
        token = current_attempt.set(attempt)

        try:
            snapshot = await _read_snapshot(
                self._control_plane_client.get_api_task_snapshot,
                task_id,
                snapshot_headers,
                snapshot_window,
                heartbeat_task,
                lease,
            )
            logger.info(
                "api task snapshot loaded",
                {
                    "taskId": task_id,
                    "taskType": task_type,
                },
            )
            if snapshot.get("taskType", task_type) != task_type:
                raise ValueError("API 快照类型与领取任务不一致")
            if task_type == "api_case_debug":
                case_run = snapshot.get("caseRun")
                if not case_run:
                    raise ValueError(f"api task {task_id} 缺少 caseRun 快照")
                result = await self._run_until_stopped(
                    "api",
                    task_id,
                    lambda: self._api_case_runner.run(case_run),
                    lease=lease,
                )
            elif task_type == "api_collection_run":
                collection_run = snapshot.get("collectionRun")
                if not collection_run:
                    raise ValueError(f"api task {task_id} 缺少 collectionRun 快照")
                result = await self._run_until_stopped(
                    "api",
                    task_id,
                    lambda: self._api_collection_runner.run(collection_run),
                    lease=lease,
                )
            else:
                raise ValueError(f"未知 API 任务类型: {task_type}")

            try:
                await self._report_completion("api", task_id, result, lease)
            except ReportDeliveryError as error:
                self._log_report_delivery_failure("api", task_id, task_type, error)
                return
            logger.info(
                "api task completed",
                {
                    "taskId": task_id,
                    "taskType": task_type,
                    "status": result.get("status"),
                    "success": result.get("success"),
                },
            )
        except ReportDeliveryError as error:
            # An item result or the final result could not be delivered.
            self._log_report_delivery_failure("api", task_id, task_type, error)
            return
        except UserStopped:
            await self._report_api_task_error(
                task, "用户已停止运行", started_at, lease=lease, status="canceled"
            )
        except ExecutionLeaseLost as error:
            self._log_lease_lost("api", task_id, error)
        except asyncio.CancelledError:
            logger.warn(
                "api task canceled during worker shutdown",
                {
                    "taskId": task_id,
                    "taskType": task_type,
                },
            )
            await self._report_api_task_error(
                task, "worker shutting down", started_at, lease=lease, status="canceled"
            )
            raise
        except Exception as e:
            current = asyncio.current_task()
            if current is not None and current.cancelling():
                logger.warn(
                    "api task canceled during worker shutdown",
                    {"taskId": task_id, "taskType": task_type, **_error_fields(e)},
                )
                await self._report_api_task_error(
                    task,
                    "worker shutting down",
                    started_at,
                    lease=lease,
                    status="canceled",
                )
                raise asyncio.CancelledError() from e
            logger.error(
                "api task execution error",
                {"taskId": task_id, "taskType": task_type, **_error_fields(e)},
            )
            await self._report_api_task_error(task, str(e), started_at, lease=lease)
        finally:
            attempt.close()
            current_attempt.reset(token)
            lease.expire()
            heartbeat_task.cancel()
            try:
                await heartbeat_task
            except asyncio.CancelledError:
                pass

    async def _report_api_task_error(
        self,
        task: dict,
        error_message: str,
        started_at: str,
        *,
        lease: TaskLease,
        status: str = "error",
    ) -> None:
        """上报 API 任务错误。"""
        if lease.is_expired():
            return
        try:
            finished_at = now_iso()
            await self._report_completion(
                "api",
                task.get("taskId", ""),
                {
                    "taskId": task.get("taskId", ""),
                    "runId": task.get("runId", ""),
                    "collectionRunId": task.get("collectionRunId", ""),
                    "collectionId": task.get("collectionId", ""),
                    "caseId": task.get("caseId", ""),
                    "status": status,
                    "success": False,
                    "startedAt": started_at,
                    "finishedAt": finished_at,
                    "durationMs": 0,
                    "errorMessage": error_message,
                    "request": {},
                    "response": {"statusCode": 0, "headersJson": "{}", "body": ""},
                    "runtimeVarsJson": "{}",
                    "extractResults": [],
                    "assertResults": [],
                },
                lease,
            )
        except ExecutionLeaseLost:
            return
        except Exception as e:
            logger.error(
                "report api task error failed",
                {"taskId": task.get("taskId", ""), **_error_fields(e)},
            )
