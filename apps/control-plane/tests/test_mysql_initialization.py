"""Run against an explicitly supplied empty, disposable MySQL database."""

import asyncio
from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from support.initial_schema_migration import assert_current_schema, migration_config
from support.mysql_initialization import (
    UNIQUE_TABLES as UNIQUE_TABLES,
)
from support.mysql_initialization import async_sessions, seed_row
from support.mysql_initialization import mysql as mysql

from alembic import command
from testing_agent.db.schema import prepare_test_data
from testing_agent.models import Base
from testing_agent.repositories.api_case import ApiCaseRepository
from testing_agent.repositories.api_collection_run import ApiCollectionRunRepository


def test_mysql_baseline_and_roundtrip(mysql):
    with mysql.connect() as connection:
        config = migration_config(connection)
        assert_current_schema(connection)
        command.upgrade(config, "head")
        command.downgrade(config, "base")
        assert sa.inspect(connection).get_table_names() == ["alembic_version"]
        command.upgrade(config, "head")
        assert_current_schema(connection)
        connection.commit()


@pytest.mark.asyncio
async def test_collection_snapshot_waits_for_same_case_lock_as_delete(mysql):
    with mysql.begin() as connection:
        case = seed_row(connection, Base.metadata.tables["api_cases"])
    engine, sessions = async_sessions(mysql)
    try:
        async with sessions() as editor, sessions() as runner:
            locked = await ApiCaseRepository(editor).get_case(case["case_id"], for_update=True)
            assert locked is not None
            snapshot = asyncio.create_task(
                ApiCollectionRunRepository(runner).list_cases(case["collection_id"])
            )
            try:
                await asyncio.sleep(0.1)
                assert not snapshot.done()
                await editor.delete(locked)
                await editor.commit()
                assert await asyncio.wait_for(snapshot, timeout=5) == []
            finally:
                if not snapshot.done():
                    snapshot.cancel()
                    await asyncio.gather(snapshot, return_exceptions=True)
    finally:
        await engine.dispose()


@pytest.mark.parametrize("partial", [False, True])
def test_stamped_mysql_test_data_sync_preserves_existing_rows(mysql, partial):
    with mysql.connect() as connection:
        config = migration_config(connection)
        table = Base.metadata.tables["api_collection_run_items"]
        item_id = uuid4().hex
        seed_row(connection, table, {"item_id": item_id, "error_message": "keep"})
        row = sa.select(table).where(table.c.item_id == item_id)
        before = dict(connection.execute(row).mappings().one())
        connection.commit()
        if partial:
            connection.exec_driver_sql(
                "ALTER TABLE test_data_versions DROP FOREIGN KEY "
                "fk_test_data_versions_file_id_stored_files"
            )
            connection.exec_driver_sql(
                "ALTER TABLE test_data_versions DROP INDEX uq_test_data_versions_asset_id"
            )
            files = Base.metadata.tables["stored_files"]
            stored = seed_row(connection, files, {"purpose": "test_data", "filename": "sample.csv"})
            versions = Base.metadata.tables["test_data_versions"]
            connection.execute(
                versions.insert().values(asset_id="asset", file_id=stored["file_id"], number=1)
            )
            connection.execute(
                table.update()
                .where(table.c.item_id == item_id)
                .values(files_snapshot=[{"fileId": stored["file_id"]}])
            )
            before = dict(connection.execute(row).mappings().one())
            connection.commit()
        else:
            connection.exec_driver_sql("DROP TABLE test_data_versions")
            connection.exec_driver_sql(
                "ALTER TABLE api_collection_run_items DROP COLUMN files_snapshot"
            )
        assert not prepare_test_data(connection, config)
        assert prepare_test_data(connection, config, sync=True)
        assert prepare_test_data(connection, config, sync=True)
        assert_current_schema(connection)
        assert dict(connection.execute(row).mappings().one()) == before
        if partial:
            assert connection.scalar(sa.select(versions.c.file_id)) == stored["file_id"]
        connection.commit()


@pytest.mark.parametrize("name", UNIQUE_TABLES)
def test_mysql_business_uniqueness_requires_hard_delete(mysql, name):
    table = Base.metadata.tables[name]
    constraint = next(
        c
        for c in table.constraints
        if isinstance(c, sa.UniqueConstraint)
        and str(c.name).startswith("uk_")
        and all(not column.nullable for column in c.columns)
    )
    with mysql.connect() as connection:
        first = seed_row(connection, table)
        business_key = {c.name: first[c.name] for c in constraint.columns}
        with pytest.raises(IntegrityError):
            seed_row(connection, table, business_key)
        connection.execute(table.delete().where(table.c.id == first["id"]))
        seed_row(connection, table, business_key)
        connection.rollback()


@pytest.mark.parametrize(("local_kind", "remote_kind"), [("project", "project")])
def test_mysql_concurrent_binding_conflict(mysql, local_kind, remote_kind):
    table = Base.metadata.tables["resource_bindings"]
    key = dict(
        provider="zentao",
        local_resource_type=local_kind,
        local_resource_id="local",
        remote_resource_type=remote_kind,
        remote_resource_id="remote",
        status="active",
    )
    # Both writers can pass a pre-check; only the database can arbitrate the insert race.
    with mysql.connect() as first, mysql.connect() as second:
        assert first.execute(sa.select(table.c.id)).first() is None
        assert second.execute(sa.select(table.c.id)).first() is None
        row = seed_row(first, table, key)
        first.commit()
        with pytest.raises(IntegrityError) as error:
            seed_row(second, table, key)
        assert "uq_binding_resource" in str(error.value.orig)
        second.rollback()
        first.execute(table.delete().where(table.c.id == row["id"]))
        first.commit()


@pytest.mark.asyncio
async def test_mysql_competing_owner_transfers_leave_exactly_one_owner(mysql):
    import asyncio

    from testing_agent.core.errors import AppError
    from testing_agent.models.project import Project
    from testing_agent.models.project_member import ProjectMember
    from testing_agent.models.user import User
    from testing_agent.repositories.project import ProjectRepository
    from testing_agent.services.project import ProjectService

    suffix = uuid4().hex
    pid, owner, a, b = (f"{key}-{suffix}" for key in ("project", "owner", "a", "b"))
    with mysql.begin() as connection:
        connection.execute(
            sa.insert(User), [dict(user_id=uid, nickname=uid) for uid in (owner, a, b)]
        )
        connection.execute(sa.insert(Project), dict(project_id=pid, user_id=owner, name=pid))
        connection.execute(
            sa.insert(ProjectMember),
            [dict(project_id=pid, user_id=uid, role="member") for uid in (a, b)],
        )
    engine, sessions = async_sessions(mysql)

    async def transfer(target):
        async with sessions() as session:
            try:
                await ProjectService(ProjectRepository(session)).transfer(owner, pid, target)
                return True
            except AppError:
                await session.rollback()
                return False

    try:
        assert sorted(await asyncio.gather(transfer(a), transfer(b))) == [False, True]
        async with sessions() as session:
            project_owner = await session.scalar(
                sa.select(Project.user_id).where(Project.project_id == pid)
            )
            members = set(
                (
                    await session.scalars(
                        sa.select(ProjectMember.user_id).where(ProjectMember.project_id == pid)
                    )
                ).all()
            )
            assert project_owner in {a, b}
            assert project_owner not in members
            assert members == {owner, a, b} - {project_owner}
    finally:
        await engine.dispose()
        with mysql.begin() as connection:
            connection.execute(sa.delete(ProjectMember).where(ProjectMember.project_id == pid))
            connection.execute(sa.delete(Project).where(Project.project_id == pid))
            connection.execute(sa.delete(User).where(User.user_id.in_((owner, a, b))))


def test_mysql_member_unique_per_project_and_bindings_unique_per_instance(mysql):
    members = Base.metadata.tables["project_members"]
    bindings = Base.metadata.tables["resource_bindings"]
    with mysql.connect() as connection:
        member = seed_row(connection, members, {"role": "member"})
        with pytest.raises(IntegrityError):
            seed_row(
                connection,
                members,
                {
                    "project_id": member["project_id"],
                    "user_id": member["user_id"],
                    "role": "viewer",
                },
            )
        seed_row(connection, members, {"user_id": member["user_id"], "role": "viewer"})
        key = {
            "provider": "zentao",
            "local_resource_type": "project",
            "local_resource_id": "same-project",
            "remote_resource_type": "project",
            "remote_resource_id": "9",
            "instance_key": "first",
        }
        seed_row(connection, bindings, key)
        with pytest.raises(IntegrityError):
            seed_row(connection, bindings, key)
        seed_row(connection, bindings, {**key, "instance_key": "second"})
        connection.rollback()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "suite_name,case_name,key,case_values",
    [
        ("FunctionTestSuite", "FunctionTestCase", "suite_id", {"title": "case"}),
        ("UiTestSuite", "UiTestCase", "suite_id", {"name": "case", "steps_json": []}),
        (
            "ApiCollection",
            "ApiCase",
            "collection_id",
            {"name": "case", "method": "GET", "url_template": "/"},
        ),
    ],
)
async def test_mysql_hard_delete_waits_for_child_and_rechecks(
    mysql, suite_name, case_name, key, case_values
):
    import asyncio

    from testing_agent import models as models
    from testing_agent.core.errors import AppError
    from testing_agent.services.resource_deletion import delete_resource

    suite_model, case_model = getattr(models, suite_name), getattr(models, case_name)
    with mysql.begin() as connection:
        parent = seed_row(connection, suite_model.__table__)
    engine, sessions = async_sessions(mysql)
    inserted, release = asyncio.Event(), asyncio.Event()

    async def create_child():
        async with sessions() as session:
            session.add(case_model(case_id=uuid4().hex, **{key: parent[key]}, **case_values))
            await session.flush()
            inserted.set()
            await release.wait()
            await session.commit()

    async def remove_parent(session, obj):
        with pytest.raises(AppError) as blocked:
            await delete_resource(session, obj)
        assert blocked.value.http_code == 409
        assert blocked.value.data["blockers"][0]["count"] == 1
        await session.rollback()

    creating = deleting = None
    try:
        async with sessions() as session:
            # Establish a REPEATABLE READ snapshot before the new child exists.
            obj = await session.scalar(
                sa.select(suite_model).where(getattr(suite_model, key) == parent[key])
            )
            creating = asyncio.create_task(create_child())
            await asyncio.wait_for(inserted.wait(), timeout=5)
            deleting = asyncio.create_task(remove_parent(session, obj))
            await asyncio.sleep(0.1)
            assert not deleting.done(), "parent deletion must wait for the child's FK lock"
            release.set()
            await asyncio.wait_for(asyncio.gather(creating, deleting), timeout=10)
    finally:
        release.set()
        tasks = [task for task in (creating, deleting) if task is not None]
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await engine.dispose()


@pytest.mark.asyncio
async def test_api_match_forward_preparation_preserves_stamped_legacy_queue(mysql):  # noqa: F811
    import importlib.util
    from pathlib import Path

    from testing_agent.repositories.worker_task import WorkerTaskRepository

    spec = importlib.util.spec_from_file_location(
        "prepare_api_interface_match_schema",
        Path(__file__).parents[1] / "scripts/prepare_api_interface_match_schema.py",
    )
    assert spec and spec.loader
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    task_id = f"legacy-{uuid4().hex}"
    with mysql.connect() as connection:
        # The fixture owns a disposable, originally empty *_test database.
        for table in (
            "api_interface_match_confirmations",
            "api_interface_match_runs",
            "api_interface_match_receipts",
        ):
            connection.exec_driver_sql(f"DROP TABLE {table}")
        connection.exec_driver_sql("ALTER TABLE worker_tasks DROP COLUMN required_capability")
        connection.execute(
            sa.text(
                "INSERT INTO worker_tasks "
                "(domain, task_id, task_type, run_id, status, "
                "worker_id, error_message, created_at) "
                "VALUES ('ai', :id, 'api_case_generate', 'existing-attempt', 'pending', '', '', "
                "CURRENT_TIMESTAMP)"
            ),
            {"id": task_id},
        )
        connection.commit()
        assert script.prepare(connection) is False
        command.upgrade(migration_config(connection), "head")
        assert script.prepare(connection) is False
        assert script.prepare(connection, apply=True) is True
        assert script.prepare(connection, apply=True) is True
        assert script.prepare(connection) is True
        assert (
            connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == "20261103_0001"
        )
        assert (
            connection.scalar(
                sa.text("SELECT COUNT(*) FROM worker_tasks WHERE task_id=:id"), {"id": task_id}
            )
            == 1
        )
        connection.commit()

    engine, sessions = async_sessions(mysql)
    try:
        async with sessions() as session:
            queue = await WorkerTaskRepository(session).claim_pending("ai")
            assert queue is not None and queue.task_id == task_id
            assert queue.required_capability is None
    finally:
        await engine.dispose()
