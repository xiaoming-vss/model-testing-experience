"""Lock the project-wide name namespace and write under the import receipt transaction."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.domain.generation_source_closure import SourceClosureError
from testing_agent.models.perf_case import PerfCase
from testing_agent.models.perf_suite import PerfSuite
from testing_agent.models.requirement import Requirement
from testing_agent.models.sprint import Sprint


async def lock_performance_target(
    session: AsyncSession, requirement_id: str, target_id: str
) -> tuple[PerfSuite, list[PerfCase]]:
    suite = await session.scalar(
        select(PerfSuite)
        .join(Sprint, Sprint.project_id == PerfSuite.project_id)
        .join(Requirement, Requirement.sprint_id == Sprint.sprint_id)
        .where(Requirement.requirement_id == requirement_id, PerfSuite.suite_id == target_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if suite is None:
        raise SourceClosureError("source_unknown")
    rows = list(
        (
            await session.scalars(
                select(PerfCase)
                .where(PerfCase.project_id == suite.project_id)
                .order_by(PerfCase.case_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).all()
    )
    return suite, rows
