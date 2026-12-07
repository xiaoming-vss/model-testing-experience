from collections.abc import AsyncIterator, Sequence
from typing import Any

from sqlalchemy import Row, Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.models.api_case import ApiCase
from testing_agent.models.api_collection import ApiCollection
from testing_agent.models.perf_case import PerfCase
from testing_agent.models.stored_file import StoredFile
from testing_agent.models.test_data_version import TestDataVersion
from testing_agent.models.ui_test_case import UiTestCase
from testing_agent.models.ui_test_suite import UiTestSuite


def published_files() -> Select[tuple[TestDataVersion, StoredFile]]:
    return (
        select(TestDataVersion, StoredFile)
        .join(StoredFile, StoredFile.file_id == TestDataVersion.file_id)
        .where(
            StoredFile.status == "attached",
            StoredFile.purpose == "test_data",
            StoredFile.resource_type == "test_data",
            StoredFile.resource_id == TestDataVersion.asset_id,
        )
    )


async def version_for_file(
    session: AsyncSession, file_id: str, *, lock: bool = False
) -> TestDataVersion | None:
    query = select(TestDataVersion).where(TestDataVersion.file_id == file_id)
    return await session.scalar(query.with_for_update() if lock else query)


async def project_version(
    session: AsyncSession, project_id: str, file_id: str
) -> Row[tuple[TestDataVersion, StoredFile]] | None:
    result = await session.execute(
        published_files().where(StoredFile.file_id == file_id, StoredFile.project_id == project_id)
    )
    return result.one_or_none()


async def lock_asset(session: AsyncSession, project_id: str, asset_id: str) -> bool:
    first = await session.execute(
        published_files().where(
            StoredFile.project_id == project_id,
            TestDataVersion.asset_id == asset_id,
            TestDataVersion.number == 1,
        )
    )
    if first.one_or_none() is None:
        return False
    # The first published version is immutable. Lock only its version row, not its storage row.
    locked = await session.scalar(
        select(TestDataVersion.id)
        .where(TestDataVersion.asset_id == asset_id, TestDataVersion.number == 1)
        .with_for_update()
    )
    return locked is not None


async def asset_versions(
    session: AsyncSession, project_id: str, asset_id: str
) -> Sequence[Row[tuple[TestDataVersion, StoredFile]]]:
    return (
        await session.execute(
            published_files()
            .where(StoredFile.project_id == project_id, TestDataVersion.asset_id == asset_id)
            .order_by(TestDataVersion.number.desc())
        )
    ).all()


async def next_version_number(session: AsyncSession, asset_id: str) -> int:
    # Locking read observes the newest committed version under MySQL repeatable read.
    number = await session.scalar(
        select(TestDataVersion.number)
        .where(TestDataVersion.asset_id == asset_id)
        .order_by(TestDataVersion.number.desc())
        .limit(1)
        .with_for_update()
    )
    return (number or 0) + 1


async def page_assets(
    session: AsyncSession, project_id: str, search: str, page: int, size: int
) -> tuple[Sequence[Row[tuple[TestDataVersion, StoredFile]]], dict[str, str], int]:
    first = (
        select(TestDataVersion.asset_id)
        .join(StoredFile, StoredFile.file_id == TestDataVersion.file_id)
        .where(
            StoredFile.project_id == project_id,
            TestDataVersion.number == 1,
            StoredFile.resource_id == TestDataVersion.asset_id,
            StoredFile.resource_type == "test_data",
            StoredFile.purpose == "test_data",
            StoredFile.status == "attached",
        )
    )
    if search:
        first = first.where(
            func.lower(StoredFile.filename).contains(search.lower(), autoescape=True)
        )
    assets = first.subquery()
    latest = (
        select(TestDataVersion.asset_id, func.max(TestDataVersion.number).label("number"))
        .join(assets, assets.c.asset_id == TestDataVersion.asset_id)
        .group_by(TestDataVersion.asset_id)
        .subquery()
    )
    total = await session.scalar(select(func.count()).select_from(assets))
    rows = await session.execute(
        published_files()
        .join(
            latest,
            (latest.c.asset_id == TestDataVersion.asset_id)
            & (latest.c.number == TestDataVersion.number),
        )
        .where(StoredFile.project_id == project_id)
        .order_by(StoredFile.completed_at.desc(), StoredFile.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    records = rows.all()
    first_names = await session.execute(
        select(TestDataVersion.asset_id, StoredFile.filename)
        .join(StoredFile, StoredFile.file_id == TestDataVersion.file_id)
        .where(
            TestDataVersion.number == 1,
            StoredFile.project_id == project_id,
            TestDataVersion.asset_id.in_([version.asset_id for version, _ in records]),
        )
    )
    return records, dict(first_names.tuples().all()), total or 0


async def current_reference_inputs(
    session: AsyncSession, project_id: str
) -> AsyncIterator[tuple[str, Row[tuple[str, str, str | None, list[Any] | None]]]]:
    queries = {
        "api": select(ApiCase.case_id, ApiCase.name, ApiCase.collection_id, ApiCase.files_json)
        .join(ApiCollection, ApiCollection.collection_id == ApiCase.collection_id)
        .where(ApiCollection.project_id == project_id, ApiCase.files_json.is_not(None)),
        "ui": select(
            UiTestCase.case_id, UiTestCase.name, UiTestCase.suite_id, UiTestCase.steps_json
        )
        .join(UiTestSuite, UiTestSuite.suite_id == UiTestCase.suite_id)
        .where(UiTestSuite.project_id == project_id),
        "perf": select(
            PerfCase.case_id, PerfCase.name, PerfCase.suite_id, PerfCase.data_files_json
        ).where(PerfCase.project_id == project_id, PerfCase.data_files_json.is_not(None)),
    }
    for domain, query in queries.items():
        rows = await session.stream(query.order_by(query.selected_columns.case_id))
        async for record in rows:
            yield domain, record
