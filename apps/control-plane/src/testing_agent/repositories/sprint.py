from __future__ import annotations

from sqlalchemy import func, select

from testing_agent.models.requirement import Requirement
from testing_agent.models.sprint import Sprint
from testing_agent.models.sprint_daily_metrics import SprintDailyMetrics
from testing_agent.repositories.base import ResourceRepository
from testing_agent.repositories.latest import latest_per_resource


class SprintRepository(ResourceRepository):
    model = Sprint
    id_column = "sprint_id"

    async def get_active_by_project_and_name(self, project_id: str, name: str) -> Sprint | None:
        return await self.session.scalar(
            select(Sprint).where(
                Sprint.project_id == project_id,
                Sprint.name == name,
            )
        )

    async def list_active_by_project(self, project_id: str) -> list[Sprint]:
        return list(
            (
                await self.session.scalars(
                    select(Sprint)
                    .where(Sprint.project_id == project_id)
                    .order_by(Sprint.created_at.desc())
                )
            ).all()
        )

    async def count_requirements_by_sprint_ids(self, sprint_ids: list[str]) -> dict[str, int]:
        if not sprint_ids:
            return {}
        rows = await self.session.execute(
            select(Requirement.sprint_id, func.count(Requirement.id))
            .where(Requirement.sprint_id.in_(sprint_ids))
            .group_by(Requirement.sprint_id)
        )
        return {sprint_id: int(count) for sprint_id, count in rows}

    async def list_latest_pass_rates_by_sprint_ids(
        self, sprint_ids: list[str]
    ) -> dict[str, float | None]:
        if not sprint_ids:
            return {}
        statement = select(
            SprintDailyMetrics.sprint_id,
            SprintDailyMetrics.function_case_executed,
            SprintDailyMetrics.function_case_success,
            SprintDailyMetrics.api_case_executed,
            SprintDailyMetrics.api_case_success,
            SprintDailyMetrics.ui_case_executed,
            SprintDailyMetrics.ui_case_success,
        ).where(SprintDailyMetrics.sprint_id.in_(sprint_ids))
        rows = await self.session.execute(
            latest_per_resource(
                statement,
                SprintDailyMetrics.sprint_id,
                SprintDailyMetrics.snapshot_date,
                SprintDailyMetrics.id,
            )
        )
        result: dict[str, float | None] = {}
        for row in rows:
            executed = (
                int(row.function_case_executed or 0)
                + int(row.api_case_executed or 0)
                + int(row.ui_case_executed or 0)
            )
            success = (
                int(row.function_case_success or 0)
                + int(row.api_case_success or 0)
                + int(row.ui_case_success or 0)
            )
            result[row.sprint_id] = round(success * 100.0 / executed, 1) if executed > 0 else None
        return result

    def add(self, sprint: Sprint) -> None:
        self.session.add(sprint)

    async def refresh(self, sprint: Sprint) -> None:
        await self.session.refresh(sprint)
