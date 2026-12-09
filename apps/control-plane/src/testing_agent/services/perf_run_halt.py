"""Stop one perf run and its queue task; shared by the single-run and suite services."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.enums import PERF_RUN_TERMINAL_STATUSES, PerfRunStatus
from testing_agent.models.perf_run import PerfRun
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.perf_run import PerfRunRepository

STOP_MESSAGE = "用户已停止运行"


async def halt_perf_run(session: AsyncSession, run_id: str) -> PerfRun | None:
    """Lock task then run, matching Worker completion, before applying a stop."""
    task = await session.scalar(
        select(WorkerTask)
        .where(WorkerTask.domain == "perf", WorkerTask.run_id == run_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    run = await PerfRunRepository(session).get_run(run_id, for_update=True)
    if run is None or run.status in PERF_RUN_TERMINAL_STATUSES:
        return run

    if run.status == PerfRunStatus.QUEUED.value and (task is None or task.status == "pending"):
        now = datetime.now(UTC)
        run.status = PerfRunStatus.CANCELED.value
        run.outcome = "stopped"
        run.error_message = STOP_MESSAGE
        run.finished_at = now
        if task is not None:
            task.status = "canceled"
            task.finished_at = now
            task.error_message = STOP_MESSAGE
        return run
    run.status = PerfRunStatus.STOPPING.value
    if task is not None:
        task.status = "stopping"
    return run
