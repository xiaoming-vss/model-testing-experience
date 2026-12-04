"""Element import sees rows committed after its MySQL transaction snapshot."""

import asyncio

import sqlalchemy as sa
from support.mysql_initialization import async_sessions, mysql, seed_row  # noqa: F401

from testing_agent.domain.ui_surface_element_plan import ElementSpec, PageGroupPlan
from testing_agent.models import Base
from testing_agent.models.ui_element import UiElement
from testing_agent.repositories.software_repository import SoftwareRepositoryRepository
from testing_agent.repositories.ui_element import UiElementRepository
from testing_agent.schemas.ui_element import UiElementGroupCreate
from testing_agent.services.ui_element import UiElementService


def test_import_reuses_groups_and_locators_from_newer_transaction(mysql):  # noqa: F811
    with mysql.begin() as connection:
        project = seed_row(connection, Base.metadata.tables["projects"])
        repository = seed_row(
            connection,
            Base.metadata.tables["software_repositories"],
            {"project_id": project["project_id"]},
        )

    async def exercise() -> None:
        engine, sessions = async_sessions(mysql, isolation_level="REPEATABLE READ")
        element = ElementSpec("保存", "表单", "test_id", "save", False)
        groups = tuple(
            PageGroupPlan(route, route, (element,), ()) for route in ("/existing", "/new")
        )
        repository_id = repository["software_repository_id"]
        actor = project["user_id"]

        try:
            async with sessions() as writer, sessions() as reader:
                first = UiElementService(
                    UiElementRepository(writer), SoftwareRepositoryRepository(writer)
                )
                second = UiElementService(
                    UiElementRepository(reader), SoftwareRepositoryRepository(reader)
                )
                await first.create_group(
                    actor,
                    repository_id,
                    UiElementGroupCreate(name="已存在", route_template="/existing"),
                )
                assert await reader.scalar(sa.select(UiElement.id).limit(1)) is None

                created = await first.import_elements(
                    actor, repository_id, project["project_id"], groups, dry_run=False
                )
                assert created.create == 2
                await writer.commit()

                repeated = await second.import_elements(
                    actor, repository_id, project["project_id"], groups, dry_run=False
                )
                assert (repeated.create, repeated.existing) == (0, 2)
                await reader.commit()
        finally:
            await engine.dispose()

    asyncio.run(exercise())
