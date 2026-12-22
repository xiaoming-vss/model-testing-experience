"""Recovery remains live without foreground claims and isolates failed domains."""

import asyncio
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest

from testing_agent.services import integration_lifecycle, worker_lease_monitor


async def test_sweep_bounds_transactions_and_continues_after_domain_failure(monkeypatch, caplog):
    from testing_agent.services.perf_suite_run import PerfSuiteRunService

    sessions = []
    calls = []

    @asynccontextmanager
    async def factory():
        session = AsyncMock()
        sessions.append(session)
        try:
            yield session
        finally:
            await session.close()

    async def expire(self, domain):
        calls.append(domain)
        if domain == "ai":
            raise RuntimeError("secret must not be logged")
        return 100 if domain == "api" else 0

    reconcile = AsyncMock(return_value=0)
    integration = AsyncMock()
    integration.expire.return_value = 0
    monkeypatch.setattr(worker_lease_monitor.WorkerLeaseRecovery, "expire_leases", expire)
    monkeypatch.setattr(PerfSuiteRunService, "reconcile_active", reconcile)
    monkeypatch.setattr(integration_lifecycle, "lifecycle", lambda session: integration)
    await worker_lease_monitor.sweep_once(factory)
    assert calls == ["ai", *(["api"] * 5), "ui", "perf"]
    assert len(sessions) == 10 and all(session.close.await_count == 1 for session in sessions)
    integration.expire.assert_awaited_once()
    reconcile.assert_awaited_once()
    assert "RuntimeError" in caplog.text and "secret must not be logged" not in caplog.text
    assert sessions[-3].commit.await_count == 1
    assert len(caplog.records) == 1
    assert "for ai" in caplog.text
    record = caplog.records[0]
    assert record.levelname == "ERROR" and record.task_domain == "ai"
    assert record.error_type == "RuntimeError"
    assert any(
        frame["function"] == "expire" for item in record.stack_trace for frame in item["frames"]
    )
    assert "secret must not be logged" not in str(record.__dict__)


async def test_suite_reconcile_failure_does_not_break_sweep(monkeypatch, caplog):
    from testing_agent.services.perf_suite_run import PerfSuiteRunService

    @asynccontextmanager
    async def factory():
        yield AsyncMock()

    async def expire(self, domain):
        return 0

    reconcile = AsyncMock(side_effect=RuntimeError("secret must not be logged"))
    integration = AsyncMock()
    integration.expire.return_value = 0
    monkeypatch.setattr(worker_lease_monitor.WorkerLeaseRecovery, "expire_leases", expire)
    monkeypatch.setattr(PerfSuiteRunService, "reconcile_active", reconcile)
    monkeypatch.setattr(integration_lifecycle, "lifecycle", lambda session: integration)

    await worker_lease_monitor.sweep_once(factory)

    reconcile.assert_awaited_once()
    assert "for perf-suite" in caplog.text
    assert "secret must not be logged" not in caplog.text


async def test_monitor_recovers_on_startup_and_retries_next_interval(monkeypatch):
    calls = []

    async def sweep(*, suite_cursor):
        calls.append("sweep")
        if calls.count("sweep") == 1:
            raise RuntimeError("temporary")

    async def sleep(seconds):
        calls.append(seconds)
        if calls.count("sweep") == 2:
            raise asyncio.CancelledError

    monkeypatch.setattr(worker_lease_monitor, "sweep_once", sweep)
    monkeypatch.setattr(worker_lease_monitor.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await worker_lease_monitor.monitor()
    assert calls == ["sweep", 5, "sweep", 5]


async def test_debug_cleanup_isolates_api_failure_from_ui(monkeypatch, caplog):
    from testing_agent.services import live_debug_cleanup

    sessions = []

    @asynccontextmanager
    async def factory():
        session = AsyncMock()
        sessions.append(session)
        yield session

    async def fail_api(session, *, cursor=None):
        raise RuntimeError("secret must not be logged")

    recover_ui = AsyncMock(return_value=1)
    monkeypatch.setattr(live_debug_cleanup, "recover_api_debug_runs", fail_api)
    monkeypatch.setattr(live_debug_cleanup, "recover_ui_debug_runs", recover_ui)

    await worker_lease_monitor.recover_debug_cleanup_once(factory)

    assert len(sessions) == 2
    recover_ui.assert_awaited_once_with(sessions[1], cursor=None)
    assert "debug-cleanup-api" in caplog.text
    assert "secret must not be logged" not in caplog.text


async def test_debug_cleanup_rolls_back_bad_record_and_continues(caplog):
    from testing_agent.services.live_debug_cleanup import _recover_debug_records

    session = AsyncMock()
    calls = []

    async def finish(current_session, task_id):
        calls.append(task_id)
        if task_id == "broken":
            raise ValueError("secret must not be logged")
        return True

    assert await _recover_debug_records(session, ["broken", "healthy"], "ui", finish) == 1
    assert calls == ["broken", "healthy"]
    session.rollback.assert_awaited_once()
    assert "broken" in caplog.text
    assert "secret must not be logged" not in caplog.text


async def test_background_sweep_drains_persisted_backlog_without_worker(monkeypatch):
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import func, insert, select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from support.api_run_scope import seed
    from support.stored_files import longtext_sqlite  # noqa: F401

    from testing_agent.models import Base
    from testing_agent.models.api_case_run import ApiCaseRun
    from testing_agent.models.worker_task import WorkerTask
    from testing_agent.repositories.worker_task import WorkerTaskRepository
    from testing_agent.schemas.workers import WorkerClaimRequest, WorkerTaskEventRequest
    from testing_agent.services.worker_task import WorkerTaskService

    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with sessions() as session:
            await session.run_sync(seed)
            await session.execute(
                insert(ApiCaseRun),
                [
                    {
                        "run_id": f"r{i}",
                        "case_id": "api-case",
                        "collection_id": "collection",
                        "project_id": "p1",
                        "environment_id": "env",
                        "trigger_user_id": "u1",
                        "status": "running",
                    }
                    for i in range(201)
                ],
            )
            await session.execute(
                insert(WorkerTask),
                [
                    {
                        "domain": "api",
                        "task_id": f"q{i}",
                        "run_id": f"r{i}",
                        "task_type": "api_case_debug",
                        "worker_id": "old",
                        "status": "running",
                        "lease_expires_at": datetime.now(UTC) - timedelta(minutes=1),
                    }
                    for i in range(201)
                ],
            )
            session.add(
                ApiCaseRun(
                    run_id="ready-run",
                    case_id="api-case",
                    collection_id="collection",
                    project_id="p1",
                    requirement_id="req",
                    requirement_name="req",
                    sprint_id="s1",
                    sprint_name="s1",
                    environment_id="env",
                    trigger_user_id="u1",
                    status="pending",
                )
            )
            session.add(
                WorkerTask(
                    domain="api",
                    task_id="ready",
                    run_id="ready-run",
                    task_type="api_case_debug",
                    status="pending",
                )
            )
            await session.commit()
        async with sessions() as session:
            claimed = await WorkerTaskService(WorkerTaskRepository(session)).claim(
                "api", WorkerClaimRequest(workerId="fresh")
            )
            assert claimed["taskId"] == "ready"
            assert (
                await session.scalar(
                    select(func.count()).select_from(WorkerTask).where(WorkerTask.status == "error")
                )
                == 0
            )
        from testing_agent.services import worker_lease_recovery

        complete = worker_lease_recovery.complete_domain_run

        async def fail_after_business_update(*args):
            await complete(*args)
            raise RuntimeError("temporary database failure")

        with monkeypatch.context() as patches:
            patches.setattr(
                worker_lease_recovery, "complete_domain_run", fail_after_business_update
            )
            await worker_lease_monitor.sweep_once(sessions)
        async with sessions() as session:
            assert (
                await session.scalar(
                    select(func.count()).select_from(WorkerTask).where(WorkerTask.status == "error")
                )
                == 0
            )
            assert (
                await session.scalar(
                    select(func.count()).select_from(ApiCaseRun).where(ApiCaseRun.status == "error")
                )
                == 0
            )
        sizes = []
        original = worker_lease_monitor.WorkerLeaseRecovery.expire_leases

        async def measured(self, domain):
            result = await original(self, domain)
            if domain == "api":
                sizes.append(result)
            return result

        monkeypatch.setattr(worker_lease_monitor.WorkerLeaseRecovery, "expire_leases", measured)
        await worker_lease_monitor.sweep_once(sessions)
        assert sizes == [100, 100, 1]
        async with sessions() as session:
            assert (
                await session.scalar(
                    select(func.count()).select_from(WorkerTask).where(WorkerTask.status == "error")
                )
                == 201
            )
            assert (
                await session.scalar(
                    select(func.count()).select_from(ApiCaseRun).where(ApiCaseRun.status == "error")
                )
                == 201
            )
            # The late completion is acknowledged as the recorded failure, not applied.
            late = await WorkerTaskService(WorkerTaskRepository(session)).complete(
                "api", "q0", WorkerTaskEventRequest(workerId="old", status="success")
            )
            assert late == {"taskId": "q0", "workerId": "old", "status": "error"}
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_api_only_lifespan_does_not_start_background_jobs(monkeypatch):
    from testing_agent.app import create_api_app

    def forbidden(*args):
        pytest.fail("API role must not start a scheduler")

    monkeypatch.setattr(worker_lease_monitor, "background_jobs", forbidden)
    async with worker_lease_monitor.lifespan(create_api_app()):
        pass


async def test_scheduler_role_starts_and_stops_all_enabled_jobs(monkeypatch):
    from types import SimpleNamespace

    from testing_agent.main import run_scheduler
    from testing_agent.services import (
        agent_access,
        file_cleanup,
        ldap_reconcile,
        perf_archive,
        sprint_metrics_scheduler,
    )

    expected = {
        "ldap",
        "daily_metrics",
        "files",
        "leases",
        "debug_cleanup",
        "reports",
        "agent_retention",
    }
    started = set()
    stopped = set()
    ready = asyncio.Event()
    signals = []
    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "add_signal_handler", lambda _, callback: signals.append(callback))
    monkeypatch.setattr(loop, "remove_signal_handler", lambda _: signals.clear())

    async def watch(*args):
        name = asyncio.current_task().get_name()
        started.add(name)
        if started == expected:
            ready.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.add(name)

    for module, name in (
        (worker_lease_monitor, "monitor"),
        (worker_lease_monitor, "monitor_debug_cleanup"),
        (file_cleanup, "monitor_files"),
        (agent_access, "monitor_agent_history"),
        (ldap_reconcile, "monitor_ldap"),
        (perf_archive, "monitor_reports"),
        (sprint_metrics_scheduler, "monitor_daily_metrics"),
    ):
        monkeypatch.setattr(module, name, watch)
    settings = SimpleNamespace(s3=SimpleNamespace(enabled=True), database_url="sqlite+aiosqlite://")
    async with asyncio.timeout(3), asyncio.TaskGroup() as group:
        group.create_task(run_scheduler(settings))
        await ready.wait()
        signals[0]()
    assert not signals
    assert started == stopped == expected
