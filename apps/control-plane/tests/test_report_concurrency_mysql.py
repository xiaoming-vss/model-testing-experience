"""Concurrent report dispatch uses the iteration lock, even on first creation."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import sqlalchemy as sa
from support.mysql_initialization import (
    async_sessions,
    capture_statements,
    seed_row,
    wait_for_lock_wait,
)
from support.mysql_initialization import mysql as mysql

from testing_agent.core.errors import AppError
from testing_agent.models.ai_execution import AiExecution
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.sprint import Sprint
from testing_agent.models.sprint_daily_metrics import SprintDailyMetrics
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.ai_generate_task import AiGenerateTaskRepository
from testing_agent.repositories.sprint_daily_metrics import SprintDailyMetricsRepository
from testing_agent.services.ai_report import TestReportWorkflow
from testing_agent.services.ai_task_scope import GenerationAccess
from testing_agent.services.sprint_daily_metrics import SprintDailyMetricsService


@pytest.mark.parametrize("existing", [False, True])
async def test_report_waits_for_current_daily_metrics_as_project_member(
    mysql, monkeypatch, existing
):
    from testing_agent.models.project_member import ProjectMember

    due = datetime(2026, 12, 9, 17, tzinfo=UTC)
    now = due + timedelta(minutes=1)
    snapshot_date = due.date()
    with mysql.begin() as connection:
        sprint = seed_row(connection, Sprint.__table__)
        connection.execute(
            sa.update(Sprint)
            .where(Sprint.sprint_id == sprint["sprint_id"])
            .values(
                start_time=due - timedelta(days=1),
                end_time=due + timedelta(days=1),
            )
        )
        member = seed_row(connection, ProjectMember.__table__, {"project_id": sprint["project_id"]})
        if existing:
            seed_row(
                connection,
                SprintDailyMetrics.__table__,
                {
                    "project_id": sprint["project_id"],
                    "sprint_id": sprint["sprint_id"],
                    "snapshot_date": snapshot_date,
                    "function_case_total": 7,
                    "updated_at": due - timedelta(minutes=1),
                },
            )

    monkeypatch.setattr("testing_agent.services.ai_report.require_personal_connection", AsyncMock())
    engine, sessions = async_sessions(mysql)
    try:
        async with sessions() as collector, sessions() as reporter, sessions() as observer:
            collector_repo = SprintDailyMetricsRepository(collector)
            connection_id = await collector.scalar(sa.text("SELECT CONNECTION_ID()"))
            await collector_repo.lock_sprint(sprint["sprint_id"])
            repository = AiGenerateTaskRepository(reporter)
            workflow = TestReportWorkflow(
                repository=repository,
                sprint_daily_metrics_service=SprintDailyMetricsService(
                    SprintDailyMetricsRepository(reporter)
                ),
                ensure_project_access=GenerationAccess(repository).ensure_project_access,
            )
            async with asyncio.timeout(10), asyncio.TaskGroup() as group:
                report = group.create_task(
                    workflow.run_test_report(
                        sprint["project_id"],
                        {
                            "sprintId": sprint["sprint_id"],
                            "connectionId": "llm",
                            "snapshotDate": snapshot_date.isoformat(),
                        },
                        member["user_id"],
                    )
                )
                await wait_for_lock_wait(observer, blocked_by=connection_id)
                assert await SprintDailyMetricsService(collector_repo).collect_scheduled(
                    sprint["sprint_id"], now, due
                )
            attempt = await reporter.scalar(
                sa.select(AiGenerationAttempt).where(
                    AiGenerationAttempt.execution_id == report.result()["runId"]
                )
            )
            assert attempt.input_snapshot_json["source"]["dailyMetrics"]["function"]["total"] == 0
    finally:
        await engine.dispose()
        with mysql.begin() as connection:
            connection.execute(
                sa.delete(WorkerTask).where(WorkerTask.task_type == "test_report_generate")
            )
            connection.execute(
                sa.delete(AiGenerateTask).where(AiGenerateTask.sprint_id == sprint["sprint_id"])
            )


async def test_concurrent_report_dispatch_creates_only_one_run(mysql, monkeypatch):  # noqa: F811
    with mysql.begin() as connection:
        sprint = seed_row(connection, Sprint.__table__)
    monkeypatch.setattr(
        "testing_agent.services.ai_report.require_personal_connection", AsyncMock(return_value=None)
    )

    async def metrics(*args):
        await asyncio.sleep(0.1)
        return {"function": {"total": 1}}

    engine, sessions = async_sessions(mysql)
    statements = capture_statements(engine)
    body = {"sprintId": sprint["sprint_id"], "connectionId": "llm", "snapshotDate": "2026-01-15"}

    async def dispatch():
        async with sessions() as session:
            repository = AiGenerateTaskRepository(session)
            workflow = TestReportWorkflow(
                repository=repository,
                sprint_daily_metrics_service=SimpleNamespace(get=metrics),
                ensure_project_access=AsyncMock(),
            )
            try:
                return await workflow.run_test_report(sprint["project_id"], body, "user")
            except AppError:
                await session.rollback()
                return None

    try:
        results = await asyncio.wait_for(asyncio.gather(dispatch(), dispatch()), timeout=15)
        assert sum(result is not None for result in results) == 1
        assert not any("ai_generate_task_runs" in statement for statement in statements)
        async with sessions() as session:
            count = await session.scalar(
                sa.select(sa.func.count())
                .select_from(AiExecution)
                .join(AiGenerateTask, AiGenerateTask.task_id == AiExecution.task_id)
                .where(AiGenerateTask.sprint_id == sprint["sprint_id"])
            )
            assert count == 1
    finally:
        await engine.dispose()
        with mysql.begin() as connection:
            connection.execute(
                sa.delete(WorkerTask).where(WorkerTask.task_type == "test_report_generate")
            )
            connection.execute(
                sa.delete(AiGenerateTask).where(AiGenerateTask.sprint_id == sprint["sprint_id"])
            )
