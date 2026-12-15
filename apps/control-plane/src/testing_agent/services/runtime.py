from datetime import UTC, datetime, timedelta
from typing import get_args

from testing_agent.core.errors import ErrNotFound
from testing_agent.core.utc import as_utc
from testing_agent.repositories.runtime import ACTIVE, RuntimeRepository
from testing_agent.schemas.runtime import (
    DatabaseView,
    Domain,
    NodeUpdate,
    NodeView,
    Policy,
    QueueView,
    RuntimeView,
    TaskView,
)


class RuntimeService:
    def __init__(self, repository: RuntimeRepository):
        self.repository = repository

    async def database(self) -> DatabaseView:
        return DatabaseView.model_validate(await self.repository.database())

    async def overview(self) -> RuntimeView:
        data = await self.repository.inventory()
        now = datetime.now(UTC)
        queues = {d: QueueView(domain=d) for d in get_args(Domain)}
        for domain, status, count, first in data["counts"]:
            if domain not in queues:
                continue
            queue = queues[domain]
            if status in ACTIVE:
                queue.active += count
            elif status == "unknown":
                queue.unknown += count
            else:
                queue.pending += count
                queue.oldest_seconds = max(
                    queue.oldest_seconds, int((now - as_utc(first)).total_seconds())
                )
        nodes = []
        for node in data["nodes"]:
            count, heartbeat = data["active"].get((node.domain, node.worker_id), (0, None))
            seen = as_utc(node.last_seen_at)
            if heartbeat:
                seen = max(seen, as_utc(heartbeat))
            nodes.append(
                NodeView(
                    domain=node.domain,
                    worker_id=node.worker_id,
                    labels=node.labels,
                    draining=node.draining,
                    active=count,
                    last_seen_at=seen,
                    online=now - seen <= timedelta(seconds=90),
                    capabilities=node.capabilities,
                )
            )
        tasks = [
            TaskView(
                domain=d,
                project_id=pid,
                task_id=tid,
                task_type=kind,
                status=status,
                worker_id=worker,
                created_at=as_utc(created),
                trace_id=parent[3:35] if parent else None,
            )
            for d, pid, tid, kind, status, worker, created, parent in data["tasks"]
        ]
        return RuntimeView(
            tasks=tasks,
            queues=list(queues.values()),
            nodes=nodes,
            projects=dict(data["projects"]),
            policies=[Policy.model_validate(rule, from_attributes=True) for rule in data["rules"]],
        )

    async def update_node(self, body: NodeUpdate) -> None:
        if not await self.repository.set_node(
            body.domain, body.worker_id, body.labels, body.draining
        ):
            raise ErrNotFound()
        await self.repository.commit()

    async def update_policy(self, body: Policy) -> None:
        if not await self.repository.set_policy(
            body.project_id, body.domain, body.required_label, body.max_active
        ):
            raise ErrNotFound()
        await self.repository.commit()
