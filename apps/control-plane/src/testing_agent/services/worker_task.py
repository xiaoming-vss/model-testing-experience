from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from testing_agent.core.enums import RUN_CLOSED_STATUSES, RunStatus
from testing_agent.core.errors import (
    AppError,
    ErrBadRequest,
    ErrForbidden,
    ErrNotFound,
    ErrWorkerLeaseLost,
    dynamic_error,
)
from testing_agent.core.sid import new_id
from testing_agent.domain.api_dependency_graph import CAPABILITY as API_SCENARIO_CAPABILITY
from testing_agent.domain.api_interface_match import MATCH_TYPE
from testing_agent.domain.generation_chain import HISTORICAL_STAGES
from testing_agent.domain.worker_context import ApiWorkerContext
from testing_agent.models.api_case_run import ApiCaseRun
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.worker_task import WorkerTaskRepository
from testing_agent.schemas.workers import (
    WorkerClaimRequest,
    WorkerProgressRequest,
    WorkerTaskEventRequest,
)
from testing_agent.services.api_interface_match_gate import disabled_match_capabilities
from testing_agent.services.code_risk_analysis import gitlab_credentials_payload
from testing_agent.services.execution_secrets import private_payload, redact
from testing_agent.services.integration_credentials import IntegrationCredentialCipher
from testing_agent.services.personal_authorization import require_personal_connection
from testing_agent.services.stage_storage.worker_service import DirectStageWorkerService
from testing_agent.services.test_run_notifications import (
    notify_run_changed,
    notify_task_control,
    notify_ui_debug_execution_finished,
)
from testing_agent.services.worker import (
    build_snapshot,
    complete_domain_run,
    find_task,
    llm_credentials_payload,
)
from testing_agent.services.worker_authorization import (
    ExecutionAuthority,
    authorize_execution,
)
from testing_agent.services.worker_domains import api as api_domain
from testing_agent.services.worker_domains import perf as perf_domain
from testing_agent.services.worker_domains import ui as ui_domain
from testing_agent.services.worker_domains.events import (
    LEASE_SECONDS,
    apply_event_to_task,
    ensure_final_status,
    parse_event_time,
    task_payload,
    update_task_claimed,
)
from testing_agent.services.worker_domains.guard import (
    ensure_event_identity,
    ensure_worker_lease,
    ensure_worker_match,
    is_late_event,
)

logger = logging.getLogger(__name__)


class WorkerTaskService:
    def __init__(
        self,
        repository: WorkerTaskRepository,
        credential_cipher: IntegrationCredentialCipher | None = None,
    ):
        self.repository = repository
        self.credential_cipher = credential_cipher

    async def ui_artifact_authority(self, task_id: str, worker_id: str) -> ExecutionAuthority:
        """Load the locked UI task and recheck the worker's current execution right."""
        task = await find_task(self.repository.session, "ui", task_id)
        ensure_worker_match(task, worker_id)
        return await authorize_execution(self.repository.session, task)

    async def validate_ui_artifacts(self, task_id, body):
        import re

        from testing_agent.models.stored_file import StoredFile

        paths = [body.trace_path] if body.trace_path else []
        for step in body.step_results or []:
            if isinstance(step, dict) and step.get("screenshotPath"):
                paths.append(step["screenshotPath"])
        for path in paths:
            match = re.fullmatch(r"/v1/files/([a-zA-Z0-9-]+)/download", path)
            if not match:
                raise ErrBadRequest()
            row = await self.repository.session.scalar(
                select(StoredFile).where(
                    StoredFile.file_id == match[1],
                    StoredFile.status == "attached",
                    StoredFile.resource_type == "ui_worker_task",
                    StoredFile.resource_id == task_id,
                )
            )
            if row is None:
                raise ErrForbidden()

    async def expire_leases(self, domain: str) -> int:
        tasks = (
            await self.repository.expired_tasks(
                domain, disabled_capabilities=disabled_match_capabilities()
            )
            if domain == "ai"
            else await self.repository.expired_tasks(domain)
        )
        processed = []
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
                final_status = "error" if domain in {"api", "ui"} else "failed"
                reason = "Worker 心跳超时，执行已终止，请重试"
            body = WorkerTaskEventRequest(
                worker_id=task.worker_id,
                status=final_status,
                error_message=reason,
            )
            if domain in {"api", "ui"}:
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
                await api_domain.complete_run(
                    self.repository.session, task, body, system_message=True
                )
            else:
                await complete_domain_run(self.repository.session, domain, task, body)
            processed.append(task)
        await self.repository.commit()
        for task in processed:
            await notify_run_changed(domain, task.run_id)
            if domain == "perf":
                from testing_agent.services.perf_suite_run import (
                    on_child_completed_after_commit,
                )

                await on_child_completed_after_commit(self.repository.session, task.run_id)
                continue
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
        return len(processed)

    async def claim(self, domain: str, body: WorkerClaimRequest) -> dict | None:
        if not body.worker_id or not body.worker_id.strip():
            raise ErrBadRequest()
        capabilities = (
            tuple(sorted(set(body.capabilities) - disabled_match_capabilities()))
            if domain == "ai"
            else (API_SCENARIO_CAPABILITY,)
            if domain == "api" and API_SCENARIO_CAPABILITY in body.capabilities
            else ()
        )
        task = (
            await self.repository.claim_pending(domain, capabilities)
            if capabilities
            else await self.repository.claim_pending(domain)
        )
        return await self._claim_task(domain, task, body)

    async def claim_api_ui(self, body: WorkerClaimRequest) -> dict | None:
        """Claim the oldest API/UI task with the same lease and authorization checks."""
        if not body.worker_id or not body.worker_id.strip():
            raise ErrBadRequest()
        # Authorization may retire a queued task; keep looking so a rejected
        # task does not make this worker sleep while later work is available.
        for _ in range(100):
            task = (
                await self.repository.claim_oldest_api_ui((API_SCENARIO_CAPABILITY,))
                if API_SCENARIO_CAPABILITY in body.capabilities
                else await self.repository.claim_oldest_api_ui()
            )
            if task is None:
                return None
            payload = await self._claim_task(task.domain, task, body)
            if payload is not None:
                return payload
        return None

    async def _claim_task(self, domain: str, task: WorkerTask | None, body: WorkerClaimRequest):
        if task is None:
            return None
        if domain == "ai":
            direct = DirectStageWorkerService(self.repository.session)
            if await direct.is_direct(task):
                try:
                    return await direct.claim(task, body)
                except AppError as exc:
                    if exc.code == ErrForbidden.code:
                        return None
                    raise
            raise dynamic_error(
                ErrBadRequest, "AI 队列未关联有效的阶段尝试，请停止 Worker 并完成切换"
            )
        try:
            authority = await authorize_execution(self.repository.session, task, pending=True)
        except AppError as exc:
            if exc.code != ErrForbidden.code:
                raise
            return None
        run = authority.run
        direct_debug = (
            domain == "api"
            and task.task_type == "api_case_debug"
            and isinstance(run, ApiCaseRun)
            and run.trigger_type == "live_debug"
            and not run.collection_run_id
        )
        context = (
            ApiWorkerContext(run.case_id, run.collection_id, None)
            if direct_debug
            else await self.repository.execution_context(task)
        )
        await update_task_claimed(task, body)
        if domain == "api":
            if not isinstance(context, ApiWorkerContext):
                raise ErrBadRequest()
            if direct_debug:
                run.status = RunStatus.QUEUED.value
            else:
                await api_domain.mark_claimed(self.repository, task, context)
        await self.repository.commit()
        payload = task_payload(task, context)
        payload["leaseSeconds"] = LEASE_SECONDS
        await notify_run_changed(domain, task.run_id)
        return payload

    async def snapshot(self, domain: str, task_id: str) -> dict:
        # Read the current task first so revocation and expiry serialize with
        # input delivery before the request opens its consistent read view.
        task = await find_task(self.repository.session, domain, task_id)
        if domain == "ai":
            direct = DirectStageWorkerService(self.repository.session)
            if await direct.is_direct(task):
                payload = await direct.snapshot(task)
                await self.repository.commit()
                return payload
            raise ErrNotFound()
        if domain == "api" and task.task_type == "api_collection_run":
            ensure_worker_lease(task)
        await authorize_execution(self.repository.session, task, read_only=True)
        return await build_snapshot(self.repository.session, domain, task)

    async def _finish_api_collection_before_start(
        self, task: WorkerTask, status: str, reason: str
    ) -> None:
        from testing_agent.services.test_run_stop import finish_stopped_items

        body = WorkerTaskEventRequest(worker_id=task.worker_id, status=status, error_message=reason)
        await finish_stopped_items(
            self.repository.session,
            task,
            interrupted=status == RunStatus.FAILED.value,
            reason=reason,
        )
        await apply_event_to_task(task, body, status)
        task.lease_expires_at = task.finished_at
        await api_domain.complete_run(self.repository.session, task, body, system_message=True)
        await self.repository.commit()
        await notify_run_changed("api", task.run_id)

    async def started(self, domain: str, task_id: str, body: WorkerTaskEventRequest) -> dict:
        task = await find_task(self.repository.session, domain, task_id)
        if domain == "ai":
            direct = DirectStageWorkerService(self.repository.session)
            if await direct.is_direct(task):
                return await direct.started(task, body)
            raise ErrNotFound()
        if is_late_event(task, body):
            # Nothing has run yet: acknowledging would let the worker start a finished task.
            raise ErrWorkerLeaseLost()
        api_collection = domain == "api" and task.task_type == "api_collection_run"
        if api_collection:
            ensure_worker_match(task, body.worker_id)
        authority = await authorize_execution(self.repository.session, task)
        if not api_collection:
            ensure_worker_match(task, body.worker_id)
        if domain in {"api", "ui"} and task.status == "stopping":
            if api_collection and task.started_at is None and authority.run.started_at is None:
                await self._finish_api_collection_before_start(
                    task, RunStatus.CANCELED.value, "运行已停止"
                )
                raise ErrWorkerLeaseLost()
            return {"taskId": task_id, "workerId": body.worker_id}
        started_at = parse_event_time(body.started_at)
        if body.started_at and started_at is None:
            raise ErrBadRequest()
        if api_collection:
            try:
                await api_domain.prepare_collection_start(
                    self.repository.session, task, authority.run
                )
            except api_domain.CollectionInputUnavailable as exc:
                await self._finish_api_collection_before_start(
                    task, RunStatus.FAILED.value, exc.message
                )
                raise
        await apply_event_to_task(task, body, "running")
        if started_at is not None:
            task.started_at = started_at
            task.heartbeat_at = started_at
            task.lease_expires_at = datetime.now(UTC) + timedelta(seconds=LEASE_SECONDS)
        if domain == "api":
            await api_domain.mark_started(self.repository, task, started_at)
        if domain == "ui":
            await ui_domain.mark_started(self.repository.session, task, started_at)
        await self.repository.commit()
        await notify_run_changed(domain, task.run_id)
        return {"taskId": task_id, "workerId": body.worker_id}

    async def control_state(self, domain: str, task_id: str, worker_id: str) -> dict:
        """Read stop intent only for the current, authorized lease holder."""
        task = await find_task(self.repository.session, domain, task_id)
        if domain == "ai":
            direct = DirectStageWorkerService(self.repository.session)
            if await direct.is_direct(task):
                await direct.authorize(task)
                ensure_worker_match(task, worker_id)
                return {"stopRequested": False}
            raise ErrNotFound()
        await authorize_execution(self.repository.session, task)
        ensure_worker_match(task, worker_id)
        return {"stopRequested": task.status == "stopping"}

    async def heartbeat(self, domain: str, task_id: str, body: WorkerTaskEventRequest) -> dict:
        task = await find_task(self.repository.session, domain, task_id)
        if domain == "ai":
            direct = DirectStageWorkerService(self.repository.session)
            if await direct.is_direct(task):
                return await direct.heartbeat(task, body)
            raise ErrNotFound()
        if is_late_event(task, body, from_owner_only=False):
            # A late heartbeat must not rewrite finished_at or extend the lease.
            return {"taskId": task_id, "workerId": body.worker_id}
        await authorize_execution(self.repository.session, task)
        ensure_worker_match(task, body.worker_id)
        heartbeat_at = parse_event_time(body.heartbeat_at)
        if body.heartbeat_at and heartbeat_at is None:
            raise ErrBadRequest()
        await apply_event_to_task(task, body, task.status)
        if heartbeat_at is not None:
            task.heartbeat_at = datetime.now(UTC)
            task.lease_expires_at = task.heartbeat_at + timedelta(seconds=LEASE_SECONDS)
        await self.repository.commit()
        return {"taskId": task_id, "workerId": body.worker_id}

    async def complete(self, domain: str, task_id: str, body: WorkerTaskEventRequest) -> dict:
        if domain == "api" and api_domain.extracted_environment_values(body.extract_results):
            environment_id = await self.repository.api_case_result_environment(task_id)
            # Only immutable parent keys cross from discovery to the write transaction.
            await self.repository.rollback()
            await self.repository.lock_api_result_parents([], environment_id)
        task = await find_task(self.repository.session, domain, task_id)
        if domain == "ai" and task.task_type == MATCH_TYPE:
            from testing_agent.repositories.api_interface_config import (
                lock_configuration_completion_scope,
            )

            if await lock_configuration_completion_scope(self.repository.session, task_id):
                task = await find_task(self.repository.session, domain, task_id)
        if domain == "ai":
            direct = DirectStageWorkerService(self.repository.session)
            if await direct.is_direct(task):
                return await direct.complete(task, body)
            raise ErrNotFound()
        if domain in {"api", "ui"} and is_late_event(task, body):
            # Duplicate completion after the run closed is a no-op.
            return {"taskId": task_id, "workerId": body.worker_id, "status": task.status}
        authority = await authorize_execution(self.repository.session, task)
        ensure_worker_match(task, body.worker_id)
        if domain == "ui":
            await self.validate_ui_artifacts(task_id, body)
        status = ensure_final_status(body.status, {"success", "failed", "error", "canceled"})
        if domain in {"api", "ui"} and task.status == "stopping":
            status = "canceled"
            body = body.model_copy(update={"status": status, "success": False})
        if domain in {"api", "ui"} and status == "canceled":
            from testing_agent.services.test_run_stop import finish_stopped_items

            await finish_stopped_items(self.repository.session, task)
        await apply_event_to_task(task, body, status)
        await complete_domain_run(self.repository.session, domain, task, body)
        if domain == "api":
            task.error_message = redact(
                task.error_message, private_payload(authority.run).get("secrets", [])
            )
        if domain == "ui":
            # 私密变量的取值在运行记录里加密保存，错误信息里出现时同样打码。
            task.error_message = redact(
                task.error_message, private_payload(authority.run).get("secrets", [])
            )
        await self.repository.commit()
        await notify_run_changed(domain, task.run_id)
        if domain in {"api", "ui"} and getattr(authority.run, "trigger_type", "") == "live_debug":
            if domain == "api":
                from testing_agent.services.live_debug_cleanup import finish_api_debug

                await finish_api_debug(self.repository.session, task_id)
            else:
                from testing_agent.services.live_debug_cleanup import schedule_ui_debug_delivery

                await notify_ui_debug_execution_finished(task.run_id, status)
                schedule_ui_debug_delivery(task_id)
        return {"taskId": task_id, "workerId": body.worker_id, "status": status}

    async def start_api_collection_item(
        self, task_id: str, item_id: str, body: WorkerTaskEventRequest
    ) -> dict:
        task = await find_task(self.repository.session, "api", task_id)
        await authorize_execution(self.repository.session, task)
        ensure_worker_match(task, body.worker_id)
        ensure_event_identity(task, body)
        await api_domain.start_item(self.repository, task, item_id, body)
        await self.repository.commit()
        await notify_run_changed("api", task.run_id)
        return {"taskId": task_id, "itemId": item_id, "workerId": body.worker_id}

    async def complete_api_collection_item(
        self, task_id: str, item_id: str, body: WorkerTaskEventRequest
    ) -> dict:
        case_id, environment_id = await self.repository.api_collection_result_parents(
            task_id, item_id
        )
        # Acquire the future FK parents before the task. End the discovery view
        # first so that result/replay checks see the state after the task lock.
        await self.repository.rollback()
        if not api_domain.extracted_environment_values(body.extract_results):
            environment_id = None
        await self.repository.lock_api_result_parents([case_id] if case_id else [], environment_id)
        task = await find_task(self.repository.session, "api", task_id)
        await authorize_execution(self.repository.session, task)
        ensure_worker_match(task, body.worker_id)
        ensure_event_identity(task, body)
        status = await api_domain.complete_item(
            self.repository, task, item_id, body, id_factory=new_id
        )
        await self.repository.commit()
        await notify_run_changed("api", task.run_id)
        return {"taskId": task_id, "itemId": item_id, "status": status}

    async def update_ui_steps(
        self, task_id: str, item_id: str | None, body: WorkerTaskEventRequest
    ) -> dict:
        """Persist a current step snapshot only for the active, authorized UI task."""
        task = await find_task(self.repository.session, "ui", task_id)
        if task.status in RUN_CLOSED_STATUSES:
            # Stop/completion already closed the run; a late progress frame must
            # not reopen a step or replace the canceled snapshot.
            return {"taskId": task_id}
        authority = await authorize_execution(self.repository.session, task)
        ensure_worker_match(task, body.worker_id)
        ensure_event_identity(task, body)
        if body.step_results is None or len(body.step_results) > 10000:
            raise ErrBadRequest()
        await self.validate_ui_artifacts(task_id, body)
        step_results = redact(body.step_results, private_payload(authority.run).get("secrets", []))
        if item_id is None:
            if task.task_type != "case_debug":
                raise ErrBadRequest()
            run = await self.repository.get_ui_case_run(task.run_id)
            if run is None:
                raise ErrNotFound()
            run.step_results_json = step_results
        else:
            if task.task_type != "suite_run":
                raise ErrBadRequest()
            item = await self.repository.get_ui_item(item_id)
            if item is None:
                raise ErrNotFound()
            if item.suite_run_id != task.run_id or item.status != "running":
                raise ErrBadRequest()
            item.step_results_json = step_results
        await self.repository.commit()
        await notify_run_changed("ui", task.run_id)
        return {"taskId": task_id}

    async def start_ui_suite_item(
        self, task_id: str, item_id: str, body: WorkerTaskEventRequest
    ) -> dict:
        task = await find_task(self.repository.session, "ui", task_id)
        await authorize_execution(self.repository.session, task)
        ensure_worker_match(task, body.worker_id)
        ensure_event_identity(task, body)
        await ui_domain.start_item(self.repository, task, item_id, body)
        await self.repository.commit()
        await notify_run_changed("ui", task.run_id)
        return {"taskId": task_id, "itemId": item_id, "workerId": body.worker_id}

    async def complete_ui_suite_item(
        self, task_id: str, item_id: str, body: WorkerTaskEventRequest
    ) -> dict:
        task = await find_task(self.repository.session, "ui", task_id)
        await authorize_execution(self.repository.session, task)
        ensure_worker_match(task, body.worker_id)
        await self.validate_ui_artifacts(task_id, body)
        ensure_event_identity(task, body)
        status = await ui_domain.complete_item(self.repository, task, item_id, body)
        await self.repository.commit()
        await notify_run_changed("ui", task.run_id)
        return {"taskId": task_id, "itemId": item_id, "status": status}

    async def ai_worker_task(self, task_id: str) -> WorkerTask:
        """Load an AI task and validate its current execution authority."""
        task = await self.repository.get_worker_task("ai", task_id)
        if task is None:
            raise ErrNotFound()
        direct = DirectStageWorkerService(self.repository.session)
        if await direct.is_direct(task):
            await direct.authorize(task)
            return task
        raise ErrNotFound()

    async def llm_credentials(self, task_id: str) -> dict:
        task = await find_task(self.repository.session, "ai", task_id)
        direct = DirectStageWorkerService(self.repository.session)
        if await direct.is_direct(task):
            authority = await direct.authorize(task)
            connection = await require_personal_connection(
                self.repository.session,
                authority.actor_id,
                "llm",
                str(authority.input_snapshot.get("llmConnectionId") or ""),
                authority.task.project_id,
            )
            payload = llm_credentials_payload(task_id, connection, self.credential_cipher)
            if not str(payload.get("apiKey") or "").strip():
                await direct.fail_authorization(task)
                raise ErrForbidden()
            return payload
        raise ErrNotFound()

    async def gitlab_credentials(self, task_id: str) -> dict:
        """代码风险分析任务的 GitLab 凭据与绑定清单下发(凭据按快照复现)。

        绑定清单与 connection_id 取自任务创建时的 run 快照;access_token
        响应时解密,仅驻内存、不落盘、不入日志。
        """
        task = await find_task(self.repository.session, "ai", task_id)
        direct = DirectStageWorkerService(self.repository.session)
        if await direct.is_direct(task):
            stage_authority = await direct.authorize(task)
            if task.task_type not in {
                "code_risk_analysis",
                "repository_profile",
                "ui_case_generate",
            }:
                raise ErrNotFound()
            source = stage_authority.input_snapshot.get("source") or {}
            bindings = source.get("bindings") or []
            if not isinstance(bindings, list):
                raise ErrForbidden()
            return await gitlab_credentials_payload(
                self.repository.session,
                task.task_id,
                stage_authority.task.project_id,
                bindings,
                self.credential_cipher,
                user_id=stage_authority.actor_id,
            )
        raise ErrNotFound()

    async def ui_surface_browser(self, task_id: str) -> dict:
        from testing_agent.services.ui_surface_worker import get_ui_surface_browser

        return await get_ui_surface_browser(
            self.repository.session, task_id, cipher=self.credential_cipher
        )

    async def requirement_document(self, task_id: str):
        task = await self.ai_worker_task(task_id)
        direct = DirectStageWorkerService(self.repository.session)
        authority = await direct.authorize(task)
        if task.task_type not in {
            "requirement_analysis",
            "functional_case_generate",
            "ui_case_generate",
            "code_risk_analysis",
        }:
            raise ErrNotFound()
        source = authority.input_snapshot.get("source") or {}
        if source.get("sourceType") in HISTORICAL_STAGES:
            raise ErrNotFound()
        requirement = await self.repository.get_requirement(authority.task.requirement_id)
        if requirement is None:
            raise ErrNotFound()
        original_file, original_hash = source.get("documentFileId"), source.get("documentHash")
        if task.task_type == "requirement_analysis" and source.get("workflowVersion") == 2:
            if (original_file and original_file != requirement.document_file_id) or (
                original_hash and original_hash != requirement.document_hash
            ):
                from testing_agent.core.errors import AppError

                raise AppError(409, "原始需求文件已变更，请发起新运行；历史产物仍保留", 409)
        if not getattr(requirement, "document_file_id", ""):
            from testing_agent.core.errors import ErrRequirementFileMissing

            raise ErrRequirementFileMissing()
        return requirement

    async def progress(self, task_id: str, body: WorkerProgressRequest) -> dict:
        task = await find_task(self.repository.session, "ai", task_id)
        direct = DirectStageWorkerService(self.repository.session)
        if await direct.is_direct(task):
            return await direct.progress(task, body)
        raise ErrNotFound()
