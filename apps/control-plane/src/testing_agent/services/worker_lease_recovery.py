"""Recover one locked batch and deliver notifications only after its commit."""

import logging

from testing_agent.core.enums import RunStatus
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.worker_task import WorkerTaskRepository
from testing_agent.schemas.workers import WorkerTaskEventRequest
from testing_agent.services.api_interface_match_gate import disabled_match_capabilities
from testing_agent.services.stage_storage.worker_service import DirectStageWorkerService
from testing_agent.services.test_run_notifications import notify_run_changed, notify_task_control
from testing_agent.services.worker import complete_domain_run
from testing_agent.services.worker_domains import api as api_domain
from testing_agent.services.worker_domains import perf as perf_domain
from testing_agent.services.worker_domains.events import apply_event_to_task

logger = logging.getLogger(__name__)


class WorkerLeaseRecovery:
    def __init__(self, repository: WorkerTaskRepository) -> None:
        self.repository = repository

    async def expire_leases(self, domain: str) -> int:
        tasks = (
            await self.repository.expired_tasks(
                domain, disabled_capabilities=disabled_match_capabilities()
            )
            if domain == "ai"
            else await self.repository.expired_tasks(domain)
        )
        processed: list[WorkerTask] = []
        for task in tasks:
            if domain == "ai":
                direct = DirectStageWorkerService(self.repository.session)
                if await direct.is_direct(task):
                    await direct.expire(task)
                    processed.append(task)
                    continue
                logger.warning("AI 队列 %s 未关联有效的阶段尝试，租约未处理", task.task_id)
                continue
            if domain == "perf":
                await perf_domain.expire(
                    self.repository.session, task, "Worker 心跳超时，执行已终止，请重试"
                )
                processed.append(task)
                continue
            await self._expire_automation(domain, task)
            processed.append(task)
        await self.repository.commit()
        for task in processed:
            await self._after_commit(domain, task)
        return len(processed)

    async def _expire_automation(self, domain: str, task: WorkerTask) -> None:
        api_collection = domain == "api" and task.task_type == "api_collection_run"
        rerun_reason = None
        if api_collection and task.status in {
            RunStatus.RUNNING.value,
            RunStatus.STOPPING.value,
        }:
            rerun_reason = await api_domain.collection_input_rerun_reason(
                self.repository.session, task
            )
        if rerun_reason and task.status == RunStatus.STOPPING.value:
            # Snapshot rejection makes the old Worker exit without a
            # completion frame. Honor the stop already recorded on the task.
            final_status = RunStatus.CANCELED.value
            reason = "运行已停止"
        elif rerun_reason:
            final_status = RunStatus.FAILED.value
            reason = rerun_reason
        else:
            final_status = "error"
            reason = "Worker 心跳超时，执行已终止，请重试"
        body = WorkerTaskEventRequest(
            worker_id=task.worker_id,
            status=final_status,
            error_message=reason,
        )
        from testing_agent.services.test_run_stop import finish_stopped_items

        await finish_stopped_items(
            self.repository.session,
            task,
            interrupted=final_status != RunStatus.CANCELED.value,
            reason=reason if rerun_reason else "",
        )
        await apply_event_to_task(task, body, final_status)
        if api_collection:
            if rerun_reason:
                task.lease_expires_at = task.finished_at
            await api_domain.complete_run(self.repository.session, task, body, system_message=True)
        else:
            await complete_domain_run(self.repository.session, domain, task, body)

    async def _after_commit(self, domain: str, task: WorkerTask) -> None:
        await notify_run_changed(domain, task.run_id)
        if domain == "perf":
            from testing_agent.services.perf_suite_run import (
                on_child_completed_after_commit,
            )

            await on_child_completed_after_commit(self.repository.session, task.run_id)
            return
        if domain in {"api", "ui"}:
            await notify_task_control(task.task_id)
        if domain == "api" and task.task_type == "api_case_debug":
            api_run = await self.repository.get_api_run(task.run_id)
            if api_run is not None and api_run.trigger_type == "live_debug":
                from testing_agent.services.live_debug_cleanup import finish_api_debug

                await finish_api_debug(self.repository.session, task.task_id)
        elif domain == "ui" and task.task_type == "case_debug":
            ui_run = await self.repository.get_ui_case_run(task.run_id)
            if ui_run is not None and ui_run.trigger_type == "live_debug":
                from testing_agent.services.live_debug_cleanup import finish_ui_debug

                await finish_ui_debug(self.repository.session, task.task_id)
