from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, and_, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.domain.worker_context import WorkerExecutionContext
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.api_case_run import ApiCaseRun
from testing_agent.models.api_collection_run import ApiCollectionRun, ApiCollectionRunItem
from testing_agent.models.api_environment import ApiEnvironment
from testing_agent.models.project_skill_space import ProjectSkillSpace
from testing_agent.models.requirement import Requirement
from testing_agent.models.ui_test_case_run import UiTestCaseRun
from testing_agent.models.ui_test_suite_run import UiTestSuiteRunItem
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.api_case import lock_api_cases_for_read
from testing_agent.repositories.base import BaseRepository
from testing_agent.repositories.runtime import RuntimeRepository
from testing_agent.repositories.worker_context import read_worker_context

MATCH_PENDING_TIMEOUT = timedelta(minutes=5)


def expiry_candidate_ids(domain: str, now: datetime) -> Select[Any]:
    """Expired worker IDs in sweep order, bounded to 500 candidates.

    FORCE INDEX keeps discovery on the domain lease index: without it MySQL can
    scan the domain/task unique key and sort the whole domain before the limit.
    """
    query = (
        select(WorkerTask.id)
        .where(
            WorkerTask.domain == domain,
            WorkerTask.status.in_(["claimed", "running", "stopping"]),
            or_(WorkerTask.lease_expires_at.is_(None), WorkerTask.lease_expires_at <= now),
        )
        .with_hint(WorkerTask, "FORCE INDEX (idx_worker_domain_lease)", dialect_name="mysql")
    )
    if domain == "ai":
        # Retired or orphaned entries must not fill the bounded discovery window
        # and starve live attempts. Cutover inventory reports the old records.
        query = query.where(
            select(AiGenerationAttempt.id)
            .where(AiGenerationAttempt.id == WorkerTask.run_id)
            .exists()
        )
    return query.order_by(WorkerTask.lease_expires_at, WorkerTask.id).limit(500)


class WorkerTaskRepository(BaseRepository):
    async def api_collection_result_parents(
        self, task_id: str, item_id: str
    ) -> tuple[str | None, str | None]:
        row = (
            await self.session.execute(
                select(ApiCollectionRunItem.case_id, ApiCollectionRun.environment_id)
                .join(
                    ApiCollectionRun,
                    ApiCollectionRun.collection_run_id == ApiCollectionRunItem.collection_run_id,
                )
                .join(WorkerTask, WorkerTask.run_id == ApiCollectionRun.collection_run_id)
                .where(
                    WorkerTask.domain == "api",
                    WorkerTask.task_id == task_id,
                    WorkerTask.task_type == "api_collection_run",
                    ApiCollectionRunItem.item_id == item_id,
                )
            )
        ).one_or_none()
        return (row.case_id, row.environment_id) if row is not None else (None, None)

    async def api_case_result_environment(self, task_id: str) -> str | None:
        return await self.session.scalar(
            select(ApiCaseRun.environment_id)
            .join(WorkerTask, WorkerTask.run_id == ApiCaseRun.run_id)
            .where(
                WorkerTask.domain == "api",
                WorkerTask.task_id == task_id,
                WorkerTask.task_type == "api_case_debug",
            )
        )

    async def lock_api_result_parents(
        self, case_ids: list[str], environment_id: str | None
    ) -> None:
        await lock_api_cases_for_read(self.session, case_ids)
        if environment_id:
            await self.session.scalar(
                select(ApiEnvironment.environment_id)
                .where(ApiEnvironment.environment_id == environment_id)
                .with_for_update(read=True)
            )

    async def get_worker_task(self, domain: str, task_id: str) -> WorkerTask | None:
        row = await self.session.scalar(
            select(WorkerTask).where(
                WorkerTask.domain == domain,
                WorkerTask.task_id == task_id,
            )
        )

        return row

    async def execution_context(self, task: WorkerTask) -> WorkerExecutionContext:
        return await self.session.run_sync(lambda sync: read_worker_context(sync, task))

    async def expired_tasks(
        self, domain: str, *, disabled_capabilities: frozenset[str] = frozenset()
    ) -> list[WorkerTask]:
        # The API sweep checks input compatibility after locking each task.
        # Candidate discovery must not pin that check to an older MySQL view.
        if (
            domain == "api"
            and isinstance(self.session, AsyncSession)
            and self.session.get_bind().dialect.name == "mysql"
            and not self.session.in_transaction()
        ):
            await self.session.connection(execution_options={"isolation_level": "READ COMMITTED"})
        now = datetime.now(UTC)
        # Discover without range locks, then lock exact primary keys. This allows heartbeats
        # and other sweepers to update neighboring lease-index entries under MySQL RR.
        identifiers = await self.session.scalars(expiry_candidate_ids(domain, now))
        candidates = list(identifiers)
        if domain == "ai":
            pending = await self.session.scalars(
                select(WorkerTask.id)
                .where(
                    WorkerTask.domain == "ai",
                    WorkerTask.status == "pending",
                    WorkerTask.required_capability.is_not(None),
                    or_(
                        WorkerTask.required_capability.in_(disabled_capabilities),
                        WorkerTask.created_at <= now - MATCH_PENDING_TIMEOUT,
                    ),
                )
                .order_by(WorkerTask.created_at, WorkerTask.id)
                .limit(100)
            )
            candidates = [*pending, *candidates]
        tasks: list[WorkerTask] = []
        offset = 0
        while offset < len(candidates) and len(tasks) < 100:
            chunk = candidates[offset : offset + 100 - len(tasks)]
            offset += len(chunk)
            rows = await self.session.scalars(
                select(WorkerTask)
                .where(WorkerTask.id.in_(chunk))
                .with_hint(WorkerTask, "FORCE INDEX (PRIMARY)", dialect_name="mysql")
                .order_by(WorkerTask.id)
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            )
            for task in rows:
                if task.domain != domain:
                    continue
                if domain == "ai" and task.status == "pending" and task.required_capability:
                    if (
                        task.required_capability in disabled_capabilities
                        or task.created_at.replace(tzinfo=UTC) <= now - MATCH_PENDING_TIMEOUT
                    ):
                        tasks.append(task)
                    continue
                if task.status not in {"claimed", "running", "stopping"}:
                    continue
                lease = task.lease_expires_at
                if lease is not None and lease.replace(tzinfo=UTC) > now:
                    continue
                tasks.append(task)
        return tasks

    async def find_perf_claim(self, worker_id: str, request_id: str) -> WorkerTask | None:
        return await self.session.scalar(
            select(WorkerTask).where(
                WorkerTask.domain == "perf",
                WorkerTask.worker_id == worker_id,
                WorkerTask.claim_request_id == request_id,
            )
        )

    async def claim_pending(
        self,
        domain: str,
        capabilities: tuple[str, ...] = (),
        *,
        skip_locked: bool = True,
        worker_id: str = "",
        offered: tuple[str, ...] = (),
    ) -> WorkerTask | None:
        return await self._claim((domain,), capabilities, skip_locked, worker_id, offered)

    async def claim_oldest_api_ui(
        self,
        capabilities: tuple[str, ...] = (),
        *,
        worker_id: str = "",
        offered: tuple[str, ...] = (),
    ) -> WorkerTask | None:
        return await self._claim(("api", "ui"), capabilities, True, worker_id, offered)

    async def _claim(
        self,
        domains: tuple[str, ...],
        capabilities: tuple[str, ...],
        skip_locked: bool,
        worker_id: str,
        offered: tuple[str, ...],
    ) -> WorkerTask | None:
        # READ COMMITTED avoids next-key locks and sees newly committed quota usage.
        if (
            isinstance(self.session, AsyncSession)
            and self.session.get_bind().dialect.name == "mysql"
        ):
            await self.session.connection(execution_options={"isolation_level": "READ COMMITTED"})
        runtime = RuntimeRepository(self.session)
        nodes = {
            domain: await runtime.contact(domain, worker_id, offered)
            for domain in domains
            if worker_id
        }
        enabled = [d for d in domains if d not in nodes or not nodes[d].draining]
        if not enabled:
            return None
        query = (
            select(WorkerTask)
            .where(
                WorkerTask.domain.in_(enabled),
                WorkerTask.status == "pending",
                WorkerTask.required_capability.is_(None)
                | and_(
                    WorkerTask.required_capability.in_(capabilities),
                    WorkerTask.created_at > datetime.now(UTC) - MATCH_PENDING_TIMEOUT
                    if domains == ("ai",)
                    else true(),
                ),
            )
            .order_by(WorkerTask.created_at, WorkerTask.id)
            .with_hint(
                WorkerTask, "FORCE INDEX (idx_worker_status_created_domain)", dialect_name="mysql"
            )
            .limit(1)
            .with_for_update(skip_locked=skip_locked)
            .execution_options(populate_existing=True)
        )
        while True:
            task = await self.session.scalar(query)
            if (
                task is None
                or not nodes
                or await runtime.permits(nodes[task.domain], task.project_id)
            ):
                return task
            # Skip the whole blocked project for this domain, keeping global FIFO for the rest.
            query = query.where(
                or_(
                    WorkerTask.domain != task.domain,
                    WorkerTask.project_id.is_(None),
                    WorkerTask.project_id != task.project_id,
                )
            )

    async def get_api_item(self, item_id: str) -> ApiCollectionRunItem | None:
        return await self.session.scalar(
            select(ApiCollectionRunItem).where(ApiCollectionRunItem.item_id == item_id)
        )

    async def get_api_collection_run(self, collection_run_id: str) -> ApiCollectionRun | None:
        return await self.session.scalar(
            select(ApiCollectionRun).where(ApiCollectionRun.collection_run_id == collection_run_id)
        )

    async def get_api_run(self, run_id: str) -> ApiCaseRun | None:
        return await self.session.scalar(select(ApiCaseRun).where(ApiCaseRun.run_id == run_id))

    def add(self, row: ApiCaseRun) -> None:
        self.session.add(row)

    async def get_ui_case_run(self, run_id: str) -> UiTestCaseRun | None:
        return await self.session.scalar(
            select(UiTestCaseRun).where(UiTestCaseRun.run_id == run_id)
        )

    async def get_ui_item(self, item_id: str) -> UiTestSuiteRunItem | None:
        return await self.session.scalar(
            select(UiTestSuiteRunItem).where(UiTestSuiteRunItem.item_id == item_id)
        )

    async def default_skill(self, filename: str) -> ProjectSkillSpace | None:
        return await self.session.scalar(
            select(ProjectSkillSpace).where(
                ProjectSkillSpace.is_default.is_(True),
                ProjectSkillSpace.filename == filename,
            )
        )

    async def get_requirement(self, requirement_id: str) -> Requirement | None:
        return await self.session.scalar(
            select(Requirement).where(
                Requirement.requirement_id == requirement_id,
            )
        )

    async def refresh(self, row: object) -> None:
        await self.session.refresh(row)
