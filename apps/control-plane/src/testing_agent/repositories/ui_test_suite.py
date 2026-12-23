from __future__ import annotations

from sqlalchemy import func, select

from testing_agent.models import UiTestSuiteItem
from testing_agent.models.ui_test_suite import UiTestSuite
from testing_agent.repositories.base import ResourceRepository


class UiTestSuiteRepository(ResourceRepository):
    model = UiTestSuite
    id_column = "suite_id"

    async def get_suite(self, suite_id: str) -> UiTestSuite | None:
        return await self.session.scalar(
            select(UiTestSuite).where(
                UiTestSuite.suite_id == suite_id,
            )
        )

    async def list_by_project(self, project_id: str) -> list[UiTestSuite]:
        return list(
            (
                await self.session.scalars(
                    select(UiTestSuite)
                    .where(UiTestSuite.project_id == project_id)
                    .order_by(UiTestSuite.created_at.desc(), UiTestSuite.id.desc())
                )
            ).all()
        )

    async def counts(self, ids: list[str]) -> dict[str, int]:
        return dict(
            (
                await self.session.execute(
                    select(UiTestSuiteItem.suite_id, func.count())
                    .where(UiTestSuiteItem.suite_id.in_(ids))
                    .group_by(UiTestSuiteItem.suite_id)
                )
            )
            .tuples()
            .all()
        )

    async def lock_suite(self, suite_id: str) -> UiTestSuite | None:
        return await self.session.scalar(
            select(UiTestSuite)
            .where(UiTestSuite.suite_id == suite_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def items(self, suite_id: str, *, lock: bool = False) -> list[UiTestSuiteItem]:
        stmt = (
            select(UiTestSuiteItem)
            .where(UiTestSuiteItem.suite_id == suite_id)
            .order_by(UiTestSuiteItem.order_no, UiTestSuiteItem.id)
        )
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return list(await self.session.scalars(stmt))

    async def remove(self, item: UiTestSuiteItem) -> None:
        await self.session.delete(item)
