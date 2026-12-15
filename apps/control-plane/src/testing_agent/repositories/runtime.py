"""Worker admission. The claim transaction owns all queue and policy locks."""

from collections.abc import Sequence
from datetime import timedelta
from typing import Any, cast

from sqlalchemy import Table, func, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from testing_agent.core.utc import as_utc, naive_utcnow
from testing_agent.models.integration_job import IntegrationJob
from testing_agent.models.project import Project
from testing_agent.models.runtime import ProjectDispatch, WorkerNode
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.base import BaseRepository

ACTIVE = ("claimed", "running", "stopping")


def register(
    session: Session, domain: str, worker_id: str, capabilities: Sequence[str]
) -> WorkerNode:
    now = naive_utcnow()
    node = session.get(WorkerNode, (domain, worker_id), populate_existing=True)
    caps = sorted({name for name in capabilities if len(name) <= 100})
    if (
        node
        and node.capabilities == caps
        and as_utc(now) - as_utc(node.last_seen_at) < timedelta(seconds=15)
    ):
        return node
    table = cast(Table, WorkerNode.__table__)
    contact = {"last_seen_at": now, "capabilities": caps}
    values = {"domain": domain, "worker_id": worker_id, **contact}
    if session.get_bind().dialect.name == "mysql":
        session.execute(mysql_insert(table).values(**values).on_duplicate_key_update(**contact))
    else:
        session.execute(
            sqlite_insert(table)
            .values(**values)
            .on_conflict_do_update(index_elements=["domain", "worker_id"], set_=contact)
        )
    node = session.get(WorkerNode, (domain, worker_id), populate_existing=True)
    assert node is not None
    return node


class RuntimeRepository(BaseRepository):
    async def database(self) -> dict[str, Any]:
        from testing_agent.db.health import health

        return await health(self.session)

    async def contact(self, domain: str, worker: str, caps: Sequence[str]) -> WorkerNode:
        return await self.session.run_sync(register, domain, worker, caps)

    async def permits(self, node: WorkerNode, project_id: str | None) -> bool:
        if node.draining:
            return False
        if not project_id:
            return True
        # Lock one configured project/domain, not all projects or a global counter.
        key = (project_id, node.domain)
        if await self.session.get(ProjectDispatch, key) is None:
            return True
        rule = await self.session.get(
            ProjectDispatch, key, with_for_update=True, populate_existing=True
        )
        if rule is None:
            return True
        if rule.required_label and rule.required_label not in node.labels:
            return False
        if not rule.max_active:
            return True
        if node.domain == "integration":
            # Integration uses REPEATABLE READ. Locking reads see the latest commits.
            rows = await self.session.scalars(
                select(IntegrationJob.id)
                .where(IntegrationJob.project_id == project_id, IntegrationJob.status.in_(ACTIVE))
                .limit(rule.max_active)
                .with_for_update(read=True)
            )
            return len(rows.all()) < rule.max_active
        # WorkerTaskRepository starts each claim at READ COMMITTED.
        count = await self.session.scalar(
            select(func.count())
            .select_from(WorkerTask)
            .where(
                WorkerTask.project_id == project_id,
                WorkerTask.domain == node.domain,
                WorkerTask.status.in_(ACTIVE),
            )
        )
        return (count or 0) < rule.max_active

    async def set_node(
        self, domain: str, worker_id: str, labels: list[str], draining: bool
    ) -> bool:
        node = await self.session.get(WorkerNode, (domain, worker_id), with_for_update=True)
        if not node:
            return False
        node.labels = sorted(set(labels))
        node.draining = draining
        return True

    async def set_policy(self, project_id: str, domain: str, label: str, limit: int) -> bool:
        if not await self.session.scalar(
            select(Project.id).where(Project.project_id == project_id).with_for_update()
        ):
            return False
        rule = await self.session.get(ProjectDispatch, (project_id, domain), with_for_update=True)
        if not label and not limit:
            if rule:
                await self.session.delete(rule)
        else:
            if not rule:
                rule = ProjectDispatch(project_id=project_id, domain=domain)
                self.add(rule)
            rule.required_label, rule.max_active = label, limit
        return True

    async def inventory(self) -> dict[str, Any]:
        nodes = (
            await self.session.scalars(
                select(WorkerNode).order_by(WorkerNode.last_seen_at.desc()).limit(500)
            )
        ).all()
        projects = (
            await self.session.execute(
                select(Project.project_id, Project.name).order_by(Project.name)
            )
        ).all()
        rules = (
            await self.session.scalars(
                select(ProjectDispatch).join(
                    Project, Project.project_id == ProjectDispatch.project_id
                )
            )
        ).all()
        counts = (
            await self.session.execute(
                select(
                    WorkerTask.domain,
                    WorkerTask.status,
                    func.count(),
                    func.min(WorkerTask.created_at),
                )
                .where(WorkerTask.status.in_((*ACTIVE, "pending", "queued")))
                .group_by(WorkerTask.domain, WorkerTask.status)
            )
        ).all()
        integrations = (
            await self.session.execute(
                select(IntegrationJob.status, func.count(), func.min(IntegrationJob.created_at))
                .where(IntegrationJob.status.in_(("claimed", "running", "queued", "unknown")))
                .group_by(IntegrationJob.status)
            )
        ).all()
        active = (
            await self.session.execute(
                select(
                    WorkerTask.domain,
                    WorkerTask.worker_id,
                    func.count(),
                    func.max(WorkerTask.heartbeat_at),
                )
                .where(WorkerTask.status.in_(ACTIVE))
                .group_by(WorkerTask.domain, WorkerTask.worker_id)
            )
        ).all()
        busy = (
            await self.session.execute(
                select(
                    IntegrationJob.worker_id, func.count(), func.max(IntegrationJob.heartbeat_at)
                )
                .where(IntegrationJob.status.in_(ACTIVE))
                .group_by(IntegrationJob.worker_id)
            )
        ).all()
        tasks = (
            await self.session.execute(
                select(
                    WorkerTask.domain,
                    WorkerTask.project_id,
                    WorkerTask.task_id,
                    WorkerTask.task_type,
                    WorkerTask.status,
                    WorkerTask.worker_id,
                    WorkerTask.created_at,
                    WorkerTask.traceparent,
                )
                .order_by(WorkerTask.id.desc())
                .limit(100)
            )
        ).all()
        external = (
            await self.session.execute(
                select(
                    IntegrationJob.project_id,
                    IntegrationJob.job_id,
                    IntegrationJob.task_type,
                    IntegrationJob.status,
                    IntegrationJob.worker_id,
                    IntegrationJob.created_at,
                    IntegrationJob.traceparent,
                )
                .order_by(IntegrationJob.id.desc())
                .limit(100)
            )
        ).all()
        return dict(
            nodes=nodes,
            projects=projects,
            rules=rules,
            tasks=sorted(
                [*tasks, *(("integration", *r) for r in external)], key=lambda r: r[6], reverse=True
            )[:100],
            counts=[*counts, *(("integration", *r) for r in integrations)],
            active={
                (d, w): (n, t) for d, w, n, t in [*active, *(("integration", *r) for r in busy)]
            },
        )
