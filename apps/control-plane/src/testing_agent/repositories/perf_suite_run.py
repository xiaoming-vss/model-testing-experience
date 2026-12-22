from __future__ import annotations

from sqlalchemy import func, select

from testing_agent.core.enums import PERF_RUN_TERMINAL_STATUSES
from testing_agent.models.perf_run import PerfRun
from testing_agent.models.perf_suite_run import PerfSuiteRun, PerfSuiteRunItem
from testing_agent.repositories.base import ResourceRepository
from testing_agent.repositories.latest import latest_per_resource

ACTIVE_ITEM_STATUSES = {"queued", "running"}


class PerfSuiteRunRepository(ResourceRepository):
    model = PerfSuiteRun
    id_column = "suite_run_id"

    async def get_run(
        self, suite_run_id: str, *, for_update: bool = False, skip_locked: bool = False
    ) -> PerfSuiteRun | None:
        query = select(PerfSuiteRun).where(PerfSuiteRun.suite_run_id == suite_run_id)
        if for_update:
            query = query.with_for_update(skip_locked=skip_locked)
        return await self.session.scalar(query.execution_options(populate_existing=True))

    async def get_active_by_suite(self, suite_id: str) -> PerfSuiteRun | None:
        return await self.session.scalar(
            select(PerfSuiteRun)
            .where(
                PerfSuiteRun.suite_id == suite_id,
                PerfSuiteRun.status.in_(["queued", "running", "stopping"]),
            )
            .order_by(PerfSuiteRun.created_at.desc(), PerfSuiteRun.id.desc())
            .limit(1)
        )

    async def latest_by_suite(self, suite_id: str) -> PerfSuiteRun | None:
        return await self.session.scalar(
            select(PerfSuiteRun)
            .where(PerfSuiteRun.suite_id == suite_id)
            .order_by(PerfSuiteRun.created_at.desc(), PerfSuiteRun.id.desc())
            .limit(1)
        )

    async def latest_by_suites(self, suite_ids: list[str]) -> dict[str, PerfSuiteRun]:
        """Select only the newest run per suite for list summaries."""
        if not suite_ids:
            return {}
        latest = latest_per_resource(
            select(PerfSuiteRun.suite_run_id).where(PerfSuiteRun.suite_id.in_(suite_ids)),
            PerfSuiteRun.suite_id,
            PerfSuiteRun.created_at,
            PerfSuiteRun.id,
        )
        run_ids = list((await self.session.scalars(latest)).all())
        if not run_ids:
            return {}
        rows = (
            await self.session.scalars(
                select(PerfSuiteRun).where(PerfSuiteRun.suite_run_id.in_(run_ids))
            )
        ).all()
        return {row.suite_id: row for row in rows}

    async def list_reconciliation_candidates(
        self, *, after_id: int = 0, limit: int = 100
    ) -> list[tuple[int, str]]:
        active_items = select(PerfSuiteRunItem.id).where(
            PerfSuiteRunItem.suite_run_id == PerfSuiteRun.suite_run_id,
            PerfSuiteRunItem.status.in_(ACTIVE_ITEM_STATUSES),
        )
        live_child = select(PerfRun.id).where(
            PerfRun.run_id == PerfSuiteRunItem.child_run_id,
            PerfRun.status.not_in(PERF_RUN_TERMINAL_STATUSES),
        )
        stale_item = active_items.where(~live_child.exists())
        rows = await self.session.execute(
            select(PerfSuiteRun.id, PerfSuiteRun.suite_run_id)
            .where(
                PerfSuiteRun.id > after_id,
                PerfSuiteRun.status.in_(["queued", "running", "stopping"]),
                ~active_items.exists() | stale_item.exists(),
            )
            .order_by(PerfSuiteRun.id)
            .limit(limit)
        )
        return [(row.id, row.suite_run_id) for row in rows]

    async def list_by_project(
        self,
        project_id: str,
        *,
        suite_id: str = "",
        status: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[PerfSuiteRun], int]:
        conditions = [PerfSuiteRun.project_id == project_id]
        if suite_id:
            conditions.append(PerfSuiteRun.suite_id == suite_id)
        if status:
            conditions.append(PerfSuiteRun.status == status)
        total = await self.session.scalar(
            select(func.count()).select_from(PerfSuiteRun).where(*conditions)
        )
        rows = list(
            (
                await self.session.scalars(
                    select(PerfSuiteRun)
                    .where(*conditions)
                    .order_by(PerfSuiteRun.created_at.desc(), PerfSuiteRun.id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).all()
        )
        return rows, int(total or 0)

    async def list_items(
        self, suite_run_id: str, *, for_update: bool = False
    ) -> list[PerfSuiteRunItem]:
        query = (
            select(PerfSuiteRunItem)
            .where(PerfSuiteRunItem.suite_run_id == suite_run_id)
            .order_by(PerfSuiteRunItem.order_no.asc(), PerfSuiteRunItem.id.asc())
            .execution_options(populate_existing=True)
        )
        if for_update:
            query = query.with_for_update()
        return list(await self.session.scalars(query))

    async def get_item_by_child_run(
        self, child_run_id: str, *, for_update: bool = False
    ) -> PerfSuiteRunItem | None:
        query = select(PerfSuiteRunItem).where(PerfSuiteRunItem.child_run_id == child_run_id)
        if for_update:
            query = query.with_for_update().execution_options(populate_existing=True)
        return await self.session.scalar(query)

    def add(self, run: PerfSuiteRun) -> None:
        self.session.add(run)

    def add_item(self, item: PerfSuiteRunItem) -> None:
        self.session.add(item)

    async def refresh(self, run: PerfSuiteRun) -> None:
        await self.session.refresh(run)
