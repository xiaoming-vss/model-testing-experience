"""Real connection ownership and concurrent project limits."""

import asyncio

import pytest
from sqlalchemy import text
from support.mysql_initialization import async_sessions
from support.mysql_initialization import mysql as mysql

from testing_agent.db.scheduler import election, owns_lock
from testing_agent.models.runtime import ProjectDispatch
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.worker_task import WorkerTaskRepository


async def test_scheduler_single_owner_and_takeover(mysql):
    dsn = mysql.url.set(drivername="mysql+asyncmy").render_as_string(hide_password=False)
    async with election(dsn) as term:
        assert term and await owns_lock(*term)
        async with election(dsn) as standby:
            assert standby is None
        # Simulate a failed connection, without a cooperative RELEASE_LOCK.
        await term[0].invalidate()
        async with election(dsn) as replacement:
            assert replacement and await owns_lock(*replacement)
            assert await replacement[0].scalar(text("SELECT 1")) == 1


async def test_concurrent_claims_share_one_project_slot(mysql):
    engine, sessions = async_sessions(mysql)
    try:
        async with sessions() as session:
            from testing_agent.models.project import Project

            session.add(Project(project_id="p", user_id="u", name="test"))
            await session.flush()
            session.add(ProjectDispatch(project_id="p", domain="api", max_active=1))
            for name in ("a", "b"):
                session.add(
                    WorkerTask(
                        task_id=name,
                        domain="api",
                        project_id="p",
                        task_type="api_case_debug",
                        run_id=name,
                    )
                )
            await session.commit()

        async def claim(worker):
            async with sessions() as session:
                task = await WorkerTaskRepository(session).claim_pending("api", worker_id=worker)
                if task:
                    await asyncio.sleep(0.1)
                    task.status = "claimed"
                    task.worker_id = worker
                await session.commit()
                return task is not None

        async with asyncio.timeout(10):
            assert sum(await asyncio.gather(claim("worker-a"), claim("worker-b"))) == 1
    finally:
        await engine.dispose()


def test_runtime_schema_repair_preserves_existing_tasks(mysql):
    from testing_agent.db.governance import plan, sync

    with mysql.begin() as conn:
        before = conn.scalar(text("SELECT COUNT(*) FROM worker_tasks"))
        conn.exec_driver_sql("DROP TABLE worker_nodes")
        conn.exec_driver_sql("DROP INDEX idx_worker_project_active ON worker_tasks")
        conn.exec_driver_sql(
            "ALTER TABLE worker_tasks DROP COLUMN project_id, DROP COLUMN traceparent"
        )
        conn.exec_driver_sql("ALTER TABLE integration_jobs DROP COLUMN traceparent")
        conn.exec_driver_sql("ALTER TABLE worker_tasks MODIFY required_capability VARCHAR(64) NULL")
        assert plan(conn)
        assert sync(conn)
        assert not plan(conn)
        assert conn.scalar(text("SELECT COUNT(*) FROM worker_tasks")) == before


def test_governance_repair_and_cascade(mysql):
    from testing_agent.db.governance import describe, integrity, plan, sync

    with mysql.begin() as conn:
        assert describe(plan(conn)) == []
        assert integrity(conn) == {}
        conn.exec_driver_sql("ALTER TABLE project_dispatch DROP FOREIGN KEY fk_dispatch_project")
        conn.exec_driver_sql("DROP TABLE api_case_runs_archive")
        conn.exec_driver_sql("ALTER TABLE api_case_runs DROP COLUMN details_archived")
        conn.exec_driver_sql("DROP INDEX ix_worker_nodes_seen ON worker_nodes")
        conn.exec_driver_sql("INSERT INTO project_dispatch VALUES ('missing','api','',1)")
        assert integrity(conn)["fk_dispatch_project"] == 1

        with pytest.raises(ValueError, match="Unsafe"):
            sync(conn)
        conn.exec_driver_sql("DELETE FROM project_dispatch WHERE project_id='missing'")
        assert len(sync(conn)) == 4
        assert sync(conn) == []
        from support.mysql_initialization import seed_row

        from testing_agent.models import Project

        seed_row(conn, Project.__table__, {"project_id": "cascade-test"})
        seed_row(conn, ProjectDispatch.__table__, {"project_id": "cascade-test", "domain": "api"})
        conn.exec_driver_sql("DELETE FROM projects WHERE project_id='cascade-test'")
        assert not conn.scalar(
            text("SELECT count(*) FROM project_dispatch WHERE project_id='cascade-test'")
        )


async def test_archive_read_restore_and_health(mysql):
    from datetime import timedelta

    from sqlalchemy.orm import Session
    from support.mysql_initialization import seed_row

    from testing_agent.core.utc import naive_utcnow
    from testing_agent.db.governance import integrity
    from testing_agent.db.health import health, observe
    from testing_agent.models import PerfRun, UiTestSuiteRun, UiTestSuiteRunItem, WorkerNode
    from testing_agent.repositories.run_archive import DETAILS, hydrate, move_history, prune_nodes
    from testing_agent.schemas.runtime import DatabaseView

    cutoff = naive_utcnow() - timedelta(days=90)
    old = cutoff - timedelta(days=1)
    keys = {}
    with mysql.begin() as conn:
        for model, (_, fields) in DETAILS.items():
            values = dict(
                finished_at=old,
                status="completed" if model is PerfRun else "success",
                **{k: "log" if k == "log_tail" else [{"result": "中文"}] for k in fields},
            )
            if model is UiTestSuiteRunItem:
                values["suite_run_id"] = seed_row(
                    conn, UiTestSuiteRun.__table__, dict(status="success", finished_at=old)
                )["suite_run_id"]
            keys[model] = seed_row(conn, model.__table__, values)["id"]
        for worker, labels in (("stale", []), ("protected", ["east"])):
            seed_row(
                conn,
                WorkerNode.__table__,
                dict(worker_id=worker, domain="api", last_seen_at=old, labels=labels),
            )
    with Session(mysql) as session, session.begin():
        assert prune_nodes(session, cutoff, 10, apply=False) == 1
        assert prune_nodes(session, cutoff, 10, apply=True) == 1
        assert sum(move_history(session, cutoff, 10, apply=False).values()) == 4
        assert sum(move_history(session, cutoff, 10, apply=True).values()) == 4
    with mysql.connect() as conn:
        assert integrity(conn) == {}
    engine, sessions = async_sessions(mysql)
    observe(engine.sync_engine)
    try:
        async with sessions() as session:
            for model, (_, fields) in DETAILS.items():
                row = await session.get(model, keys[model])
                assert row.details_archived
                await hydrate(session, [row])
                assert not session.dirty
                for k in fields:
                    assert getattr(row, k) == ("log" if k == "log_tail" else [{"result": "中文"}])
            stats = DatabaseView.model_validate(await health(session))
            expected = await session.scalar(
                text(
                    "SELECT COUNT FROM information_schema.INNODB_METRICS "
                    "WHERE NAME='lock_deadlocks' AND STATUS='enabled'"
                )
            )
            assert stats.locks["innodb_deadlocks"] == expected
            assert stats.total >= 8 and stats.tables and "innodb_row_lock_waits" in stats.locks
    finally:
        await engine.dispose()
    # Damage the last family after the first three have been selected for restoration.
    with pytest.raises(ValueError, match="checksum"), Session(mysql) as session, session.begin():
        detail = session.get(DETAILS[PerfRun][0], keys[PerfRun])
        detail.sha256 = "0" * 64
        move_history(session, cutoff, 10, apply=True, restore=True)
    with Session(mysql) as session, session.begin():
        assert sum(move_history(session, cutoff, 10, apply=True, restore=True).values()) == 4
    with mysql.connect() as conn:
        assert integrity(conn) == {}


def test_retire_debug_only_old_unclaimed_ephemeral_pairs(mysql):
    from datetime import timedelta

    from sqlalchemy.orm import Session
    from support.mysql_initialization import seed_row

    from testing_agent.core.utc import naive_utcnow
    from testing_agent.models import ApiCaseRun, UiTestCaseRun
    from testing_agent.repositories.debug_backlog import retire_debug

    now = naive_utcnow()
    cutoff = now - timedelta(days=7)
    old = cutoff - timedelta(days=1)
    with mysql.begin() as conn:
        for domain, model, kind in [
            ("api", ApiCaseRun, "api_case_debug"),
            ("ui", UiTestCaseRun, "case_debug"),
        ]:
            for label in ("expired", "fresh", "manual", "owned", "started"):
                at = now if label == "fresh" else old
                rid = f"retire-{domain}-{label}"
                seed_row(
                    conn,
                    model.__table__,
                    dict(
                        run_id=rid,
                        status="pending",
                        trigger_type="manual" if label == "manual" else "live_debug",
                        created_at=at,
                    ),
                )
                seed_row(
                    conn,
                    WorkerTask.__table__,
                    dict(
                        domain=domain,
                        task_id=rid,
                        task_type=kind,
                        run_id=rid,
                        created_at=at,
                        status="pending",
                        worker_id="owner" if label == "owned" else "",
                        started_at=old if label == "started" else None,
                    ),
                )
    with Session(mysql) as session, session.begin():
        for apply in [False, True]:
            assert retire_debug(session, cutoff, 1, apply=apply) == {"api": 1, "ui": 1}
        assert retire_debug(session, cutoff, 100, apply=True) == {"api": 0, "ui": 0}
    with mysql.connect() as c:
        for table in ["api_case_runs", "ui_test_case_runs", "worker_tasks"]:
            rows = c.execute(
                text(f"select run_id,status,finished_at from {table} where run_id like 'retire-%'")
            ).all()
            assert rows
            for rid, status, end in rows:
                assert (status, end is not None) == (
                    ("canceled", True) if rid.endswith("expired") else ("pending", False)
                )


def test_failed_restore_never_archives_or_publishes(mysql, tmp_path, monkeypatch):
    from dataclasses import replace
    from unittest.mock import Mock

    import sqlalchemy as sa

    from testing_agent.cli import maintenance
    from testing_agent.core.config import get_settings
    from testing_agent.db.diagnostics import inspect_load
    from testing_agent.db.governance import BASELINE_LOCK

    base = get_settings()
    settings = replace(
        base,
        database_url=mysql.url.render_as_string(hide_password=False),
        s3=replace(
            base.s3,
            enabled=True,
            endpoint="http://localhost:1",
            bucket="isolated",
            access_key="test",
            secret_key="test",
        ),
    )

    def snapshot(settings, folder, *, online):
        assert online
        folder.mkdir()
        (folder / "manifest.json").write_text("{}")
        return {"tables": 85, "objects": 1, "referencedFiles": 1}

    root = tmp_path / "archive"
    archive = Mock()
    monkeypatch.setattr(maintenance, "move_history", archive)
    monkeypatch.setattr(maintenance, "create_backup", snapshot)
    monkeypatch.setattr(maintenance, "rehearse", Mock(return_value={"tables": 0}))
    monkeypatch.setattr(maintenance.shutil, "disk_usage", Mock(return_value=Mock(free=10**11)))
    with pytest.raises(ValueError, match="inventory"):
        maintenance.rotate(settings, root, 90, 50)
    archive.assert_not_called()
    assert not list(root.iterdir())
    with mysql.connect() as conn:
        assert conn.scalar(sa.select(sa.func.is_free_lock(BASELINE_LOCK))) == 1
        assert inspect_load(conn)["instance"]["connection_limit"] > 0
    monkeypatch.setattr(
        maintenance,
        "rehearse",
        Mock(return_value={"tables": 85, "objects": 1, "referencedFiles": 1}),
    )
    archive.return_value = {"api_case_runs": 0}
    result = maintenance.rotate(settings, root, 90, 50)
    assert result["archived"] == archive.return_value
    assert (root / result["snapshot"] / "verified.json").is_file()


def test_agent_tables_repair(mysql):
    from testing_agent.db.governance import plan, sync

    tables = [
        "agent_creation_receipts",
        "agent_candidate_checks",
        "agent_generation_runs",
        "agent_grant_actions",
        "agent_grants",
        "agent_device_requests",
        "agent_audit_events",
    ]
    with mysql.begin() as conn:
        for name in tables:
            conn.exec_driver_sql(f"DROP TABLE {name}")
        assert {(kind, table.name) for kind, table in plan(conn)} == {
            ("add_table", name) for name in tables
        }
        assert len(sync(conn)) == len(tables)
        assert sync(conn) == []
