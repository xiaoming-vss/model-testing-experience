from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.utc import naive_utcnow
from testing_agent.models.perf_report import PerfReport
from testing_agent.models.perf_run import PerfRun


async def claim(session: AsyncSession) -> tuple[PerfReport, PerfRun | None] | None:
    now = naive_utcnow()
    query = (
        select(PerfReport, PerfRun)
        .outerjoin(PerfRun, PerfRun.run_id == PerfReport.run_id)
        .where(
            PerfReport.due_at <= now,
            or_(
                PerfRun.run_id.is_(None),
                (PerfReport.status.in_(("pending", "building")))
                & (PerfRun.finished_at <= now - timedelta(seconds=5))
                & (PerfRun.trigger_type == "manual"),
            ),
        )
        .order_by(PerfReport.due_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    row = (await session.execute(query)).first()
    if not row:
        return None
    report, run = row
    report.status = "building"
    report.generation += 1
    report.due_at = now + timedelta(minutes=10)
    return report, run


async def owned(session: AsyncSession, run_id: str, generation: int) -> PerfReport | None:
    return await session.scalar(
        select(PerfReport)
        .where(
            PerfReport.run_id == run_id,
            PerfReport.generation == generation,
            PerfReport.status == "building",
            PerfReport.due_at > naive_utcnow(),
        )
        .with_for_update()
    )
