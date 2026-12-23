from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import load_only

from testing_agent.models import UiTestSuiteItem
from testing_agent.models.project import Project
from testing_agent.models.requirement import Requirement
from testing_agent.models.sprint import Sprint
from testing_agent.models.ui_test_case import UiTestCase
from testing_agent.models.ui_test_case_run import UiTestCaseRun
from testing_agent.models.ui_test_suite import UiTestSuite
from testing_agent.models.ui_test_suite_run import UiTestSuiteRun, UiTestSuiteRunItem
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.base import BaseRepository

UI_SUITE_RUN_SUMMARY_COLUMNS = (
    UiTestSuiteRun.suite_run_id,
    UiTestSuiteRun.suite_id,
    UiTestSuiteRun.environment_id,
    UiTestSuiteRun.environment_name,
    UiTestSuiteRun.project_id,
    UiTestSuiteRun.requirement_id,
    UiTestSuiteRun.requirement_name,
    UiTestSuiteRun.sprint_id,
    UiTestSuiteRun.sprint_name,
    UiTestSuiteRun.trigger_user_id,
    UiTestSuiteRun.trigger_type,
    UiTestSuiteRun.status,
    UiTestSuiteRun.total_count,
    UiTestSuiteRun.success_count,
    UiTestSuiteRun.failed_count,
    UiTestSuiteRun.error_count,
    UiTestSuiteRun.skipped_count,
    UiTestSuiteRun.trace_path,
    UiTestSuiteRun.used_variables_json,
    UiTestSuiteRun.variable_writes_json,
    UiTestSuiteRun.error_message,
    UiTestSuiteRun.started_at,
    UiTestSuiteRun.finished_at,
    UiTestSuiteRun.duration_ms,
    UiTestSuiteRun.created_at,
    UiTestSuiteRun.updated_at,
)


class UiTestCaseRunRepository(BaseRepository):
    async def get_case(self, case_id: str) -> UiTestCase | None:
        return await self.session.scalar(
            select(UiTestCase).where(
                UiTestCase.case_id == case_id,
            )
        )

    async def get_suite(
        self,
        suite_id: str,
    ) -> UiTestSuite | None:
        stmt = select(UiTestSuite).where(UiTestSuite.suite_id == suite_id)
        return await self.session.scalar(stmt)

    async def get_requirement(
        self,
        requirement_id: str,
    ) -> Requirement | None:
        stmt = select(Requirement).where(Requirement.requirement_id == requirement_id)
        return await self.session.scalar(stmt)

    async def get_sprint(self, sprint_id: str) -> Sprint | None:
        stmt = select(Sprint).where(Sprint.sprint_id == sprint_id)
        return await self.session.scalar(stmt)

    async def get_project(self, project_id: str) -> Project | None:
        return await self.session.scalar(select(Project).where(Project.project_id == project_id))

    async def list_cases(self, suite_id: str) -> list[tuple[UiTestCase, UiTestSuiteItem]]:
        rows = await self.session.execute(
            select(UiTestCase, UiTestSuiteItem)
            .join(UiTestSuiteItem)
            .where(UiTestSuiteItem.suite_id == suite_id)
            .order_by(UiTestSuiteItem.order_no, UiTestSuiteItem.id)
        )
        return list(rows.tuples())

    async def has_item(self, suite_id: str, case_id: str) -> bool:
        return bool(
            await self.session.scalar(
                select(UiTestSuiteItem.id).where(
                    UiTestSuiteItem.suite_id == suite_id, UiTestSuiteItem.case_id == case_id
                )
            )
        )

    async def get_case_run(self, run_id: str) -> UiTestCaseRun | None:
        return await self.session.scalar(
            select(UiTestCaseRun).where(UiTestCaseRun.run_id == run_id)
        )

    async def get_suite_run(self, suite_run_id: str) -> UiTestSuiteRun | None:
        return await self.session.scalar(
            select(UiTestSuiteRun).where(UiTestSuiteRun.suite_run_id == suite_run_id)
        )

    async def page_suite_runs(
        self, suite_id: str, page: int, page_size: int
    ) -> tuple[list[UiTestSuiteRun], int]:
        criteria = UiTestSuiteRun.suite_id == suite_id
        total = await self.session.scalar(
            select(func.count()).select_from(UiTestSuiteRun).where(criteria)
        )
        rows = list(
            (
                await self.session.scalars(
                    select(UiTestSuiteRun)
                    .options(load_only(*UI_SUITE_RUN_SUMMARY_COLUMNS))
                    .where(criteria)
                    .order_by(UiTestSuiteRun.created_at.desc(), UiTestSuiteRun.id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).all()
        )
        return rows, total or 0

    async def list_suite_items(self, suite_run_id: str) -> list[UiTestSuiteRunItem]:
        return list(
            (
                await self.session.scalars(
                    select(UiTestSuiteRunItem)
                    .where(UiTestSuiteRunItem.suite_run_id == suite_run_id)
                    .order_by(UiTestSuiteRunItem.order_no)
                )
            ).all()
        )

    def add_all(self, rows: list[UiTestCaseRun | UiTestSuiteRun | WorkerTask]) -> None:
        self.session.add_all(rows)

    def add(self, row: UiTestSuiteRunItem) -> None:
        self.session.add(row)

    async def refresh(self, row: object) -> None:
        await self.session.refresh(row)
