"""Queries shared by the API and UI suite-item closing paths."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.enums import RUN_ACTIVE_STATUSES
from testing_agent.domain.suite_run_items import ITEM_COUNT_FIELDS
from testing_agent.models.api_collection_run import ApiCollectionRun, ApiCollectionRunItem
from testing_agent.models.ui_test_suite_run import UiTestSuiteRun, UiTestSuiteRunItem


async def active_suite_items(
    session: AsyncSession, run_id: str, *, domain: str
) -> list[ApiCollectionRunItem] | list[UiTestSuiteRunItem]:
    if domain == "api":
        return list(
            await session.scalars(
                select(ApiCollectionRunItem)
                .where(
                    ApiCollectionRunItem.collection_run_id == run_id,
                    ApiCollectionRunItem.status.in_(RUN_ACTIVE_STATUSES),
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
    return list(
        await session.scalars(
            select(UiTestSuiteRunItem)
            .where(
                UiTestSuiteRunItem.suite_run_id == run_id,
                UiTestSuiteRunItem.status.in_(RUN_ACTIVE_STATUSES),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )


async def reconcile_item_counts(
    session: AsyncSession, run: ApiCollectionRun | UiTestSuiteRun
) -> None:
    if isinstance(run, ApiCollectionRun):
        status = ApiCollectionRunItem.status
        scope = ApiCollectionRunItem.collection_run_id == run.collection_run_id
    else:
        status = UiTestSuiteRunItem.status
        scope = UiTestSuiteRunItem.suite_run_id == run.suite_run_id
    # The caller holds the task lock. Use a current read even if authorization
    # established a MySQL snapshot before it acquired that lock.
    rows = await session.execute(
        select(status, func.count()).where(scope).group_by(status).with_for_update(read=True)
    )
    counts = dict.fromkeys(ITEM_COUNT_FIELDS.values(), 0)
    for value, count in rows:
        if field := ITEM_COUNT_FIELDS.get(value):
            counts[field] += count
    for field, count in counts.items():
        setattr(run, field, count)
