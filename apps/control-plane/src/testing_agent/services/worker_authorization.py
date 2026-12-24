"""Recheck an execution's recorded actor before delivering inputs or credentials."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, exists, or_, select

from testing_agent.core.enums import RunStatus
from testing_agent.core.errors import AppError, ErrForbidden
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.ai_generation_stage import AiGenerationStage
from testing_agent.models.api_case_run import ApiCaseRun
from testing_agent.models.api_collection_run import ApiCollectionRun
from testing_agent.models.perf_run import PerfRun
from testing_agent.models.ui_test_case_run import UiTestCaseRun
from testing_agent.models.ui_test_suite_run import UiTestSuiteRun
from testing_agent.models.user import User
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.suite_run_items import reconcile_item_counts
from testing_agent.services.environment_access import authorized_environment_vars
from testing_agent.services.project_access import require_project_id


@dataclass
class ExecutionAuthority:
    """The recorded actor a worker execution is bound to.

    API, UI and perf runs do not record a personal-connection dependency; only
    AI runs do, through ``stage_storage.authorization``.
    """

    actor: str
    project_id: str
    run: Any


async def execution_authority(session, task, *, for_update: bool = False) -> ExecutionAuthority:
    model: Any
    if task.domain == "perf":
        model, key = PerfRun, "run_id"
    elif task.domain == "api":
        model, key = (
            (ApiCollectionRun, "collection_run_id")
            if task.task_type == "api_collection_run"
            else (ApiCaseRun, "run_id")
        )
    elif task.domain == "ui":
        model, key = (
            (UiTestSuiteRun, "suite_run_id")
            if task.task_type == "suite_run"
            else (UiTestCaseRun, "run_id")
        )
    else:
        raise ErrForbidden()
    query = select(model).where(getattr(model, key) == task.run_id)
    if for_update:
        query = query.with_for_update()
    run = await session.scalar(query.execution_options(populate_existing=True))
    if run is None or not run.project_id:
        raise ErrForbidden()
    return ExecutionAuthority(run.trigger_user_id, run.project_id, run)


async def fail_authorization(session, task, authority=None):
    if task.domain not in {"api", "ui", "perf"}:
        raise ErrForbidden()
    now = datetime.now(UTC)
    message = "操作人的项目访问或个人授权已失效，请配置本人授权后重新执行"
    if task.domain in {"api", "ui"}:
        from testing_agent.services.test_run_stop import finish_stopped_items

        await finish_stopped_items(session, task, interrupted=True, reason=message)
    task.status = RunStatus.FAILED.value
    task.error_message = message
    task.finished_at = now
    task.lease_expires_at = now
    if authority:
        run = authority.run
        if isinstance(run, (ApiCollectionRun, UiTestSuiteRun)):
            await reconcile_item_counts(session, run)
        run.status = RunStatus.FAILED.value
        run.error_message = task.error_message
        run.finished_at = now
        if isinstance(run, PerfRun):
            run.outcome = "execution_error"
        if isinstance(run, UiTestCaseRun):
            from testing_agent.services.worker_domains.ui import close_running_steps

            run.step_results_json = close_running_steps(run.step_results_json, "error", message)


async def authorize_execution(
    session, task, *, pending=False, read_only=False
) -> ExecutionAuthority:
    if task.domain not in {"api", "ui", "perf"}:
        raise ErrForbidden()
    if task.status not in (
        {RunStatus.PENDING.value, RunStatus.CLAIMED.value, RunStatus.RUNNING.value}
        if pending
        else {RunStatus.CLAIMED.value, RunStatus.RUNNING.value}
        | ({RunStatus.STOPPING.value} if task.domain in {"api", "ui", "perf"} else set())
    ):
        raise ErrForbidden()
    authority = None
    try:
        authority = await execution_authority(session, task)
        if not await session.scalar(select(User.user_id).where(User.user_id == authority.actor)):
            raise ErrForbidden()
        await require_project_id(session, authority.actor, authority.project_id)
        if (
            task.domain == "api"
            or getattr(authority.run, "trigger_type", None) == "ai_draft_replay"
        ):
            await authorized_environment_vars(
                session, authority.actor, authority.run.environment_id
            )
    except AppError:
        if read_only:
            raise ErrForbidden() from None
        should_notify = task.domain in {"api", "ui"} and task.status in {
            "pending",
            "claimed",
            "running",
            "stopping",
        }
        await fail_authorization(session, task, authority)
        await session.commit()
        if should_notify:
            from testing_agent.services.test_run_notifications import (
                notify_run_changed,
                notify_task_control,
            )

            await notify_run_changed(task.domain, task.run_id)
            await notify_task_control(task.task_id)
        raise ErrForbidden() from None
    return authority


def _execution_filter(actor: str, project_id: str, connection_id: str):
    # Legacy queue rows can lack project_id. Scope by the dispatch owner instead.
    attempt = exists().where(
        AiGenerationAttempt.id == WorkerTask.run_id,
        AiGenerationAttempt.worker_task_id == WorkerTask.task_id,
        AiGenerationStage.id == AiGenerationAttempt.stage_id,
        AiGenerateTask.task_id == AiGenerationStage.task_id,
        AiGenerateTask.task_type == WorkerTask.task_type,
    )
    if actor:
        attempt = attempt.where(AiGenerationAttempt.requested_by == actor)
    if project_id:
        attempt = attempt.where(AiGenerateTask.project_id == project_id)
    ai = and_(WorkerTask.domain == "ai", attempt)
    if connection_id:
        return ai

    def owned(model, key):
        match = exists().where(key == WorkerTask.run_id)
        if actor:
            match = match.where(model.trigger_user_id == actor)
        if project_id:
            match = match.where(model.project_id == project_id)
        return match

    return or_(
        ai,
        and_(
            WorkerTask.domain == "api",
            or_(
                and_(
                    WorkerTask.task_type == "api_collection_run",
                    owned(ApiCollectionRun, ApiCollectionRun.collection_run_id),
                ),
                and_(
                    WorkerTask.task_type != "api_collection_run",
                    owned(ApiCaseRun, ApiCaseRun.run_id),
                ),
            ),
        ),
        and_(
            WorkerTask.domain == "ui",
            or_(
                and_(
                    WorkerTask.task_type == "suite_run",
                    owned(UiTestSuiteRun, UiTestSuiteRun.suite_run_id),
                ),
                and_(
                    WorkerTask.task_type != "suite_run", owned(UiTestCaseRun, UiTestCaseRun.run_id)
                ),
            ),
        ),
        and_(WorkerTask.domain == "perf", owned(PerfRun, PerfRun.run_id)),
    )


class _CurrentIdentityRead:
    """Apply current-read semantics to the shared stage identity query."""

    def __init__(self, session):
        self.session = session

    async def execute(self, query):
        return await self.session.execute(
            query.with_for_update().execution_options(populate_existing=True)
        )


async def _matches_ai(session, task, actor, project_id, connection_id) -> bool:
    from testing_agent.services.stage_storage.authorization import direct_revocation_identity

    identity = await direct_revocation_identity(session, task)
    return bool(
        identity
        and (not actor or identity.actor_id == actor)
        and (not project_id or identity.project_id == project_id)
        and (not connection_id or connection_id in identity.connection_ids)
    )


async def revoke_executions(
    session, *, actor: str = "", project_id: str = "", connection_id: str = ""
) -> list[tuple[str, str, str]]:
    """Record revocation in the same transaction; rejoining cannot revive queued work."""
    from testing_agent.services.integration_lifecycle import revoke_integrations

    if actor or project_id or connection_id:
        await revoke_integrations(
            session, actor=actor, project_id=project_id, connection_id=connection_id
        )

    active = (RunStatus.PENDING.value, RunStatus.CLAIMED.value, RunStatus.RUNNING.value)
    candidates = await session.execute(
        select(
            WorkerTask.id,
            WorkerTask.domain,
            WorkerTask.task_id,
            WorkerTask.run_id,
            WorkerTask.task_type,
        )
        .where(WorkerTask.status.in_(active), _execution_filter(actor, project_id, connection_id))
        .order_by(WorkerTask.id)
    )
    ids = []
    for row in candidates:
        # Connection dependencies include nested source bindings in the dispatch snapshot.
        if row.domain != "ai" or await _matches_ai(session, row, actor, project_id, connection_id):
            ids.append(row.id)

    notifications = []
    for pk in ids:
        # Exact PK lookups avoid a secondary-index range lock even for large batches.
        task = await session.scalar(
            select(WorkerTask)
            .where(WorkerTask.id == pk, WorkerTask.status.in_(active))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if task is None:
            continue
        if task.domain == "ai":
            from testing_agent.services.stage_storage.worker_service import DirectStageWorkerService

            if await _matches_ai(
                _CurrentIdentityRead(session), task, actor, project_id, connection_id
            ):
                await DirectStageWorkerService(session).retire_authorization(task)
            continue
        if connection_id:
            continue
        try:
            authority = await execution_authority(session, task, for_update=True)
        except AppError:
            continue
        if actor and authority.actor != actor:
            continue
        if project_id and authority.project_id != project_id:
            continue
        await fail_authorization(session, task, authority)
        if task.domain in {"api", "ui"}:
            notifications.append((task.domain, task.run_id, task.task_id))
    return notifications


async def notify_revoked_executions(tasks: list[tuple[str, str, str]]) -> None:
    """Publish only after the transaction that revoked execution commits."""
    from testing_agent.services.test_run_notifications import (
        notify_run_changed,
        notify_task_control,
    )

    for domain, run_id, task_id in tasks:
        await notify_run_changed(domain, run_id)
        await notify_task_control(task_id)
