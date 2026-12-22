"""Expire abandoned work even when no Worker remains online."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from testing_agent.core.config import Settings
from testing_agent.core.http_diagnostics import safe_exception_trace
from testing_agent.db.session import AsyncSessionLocal, get_session
from testing_agent.repositories.worker_task import WorkerTaskRepository
from testing_agent.services.worker_lease_recovery import WorkerLeaseRecovery

logger = logging.getLogger(__name__)


async def sweep_once(session_factory=AsyncSessionLocal, *, suite_cursor=None) -> None:
    from testing_agent.services.integration_lifecycle import lifecycle

    # Every batch has its own session/transaction. A failed domain cannot prevent another
    # queue from recovering; durable expiry timestamps are retried on the next tick.
    for domain in ("ai", "api", "ui", "integration", "perf"):
        try:
            for _ in range(5):
                async with session_factory() as session:
                    if domain == "integration":
                        recovered = await lifecycle(session).expire()
                        await session.commit()
                    else:
                        recovered = await WorkerLeaseRecovery(
                            WorkerTaskRepository(session)
                        ).expire_leases(domain)
                if recovered != 100:
                    break
                await asyncio.sleep(0)
        except Exception as exc:
            _log_failure(exc, domain)
    try:
        from testing_agent.services.perf_suite_run import suite_run_service

        async with session_factory() as session:
            await suite_run_service(session).reconcile_active(suite_cursor)
    except Exception as exc:
        _log_failure(exc, "perf-suite")


async def monitor() -> None:
    from testing_agent.services.perf_suite_run import SuiteSweepCursor

    suite_cursor = SuiteSweepCursor()
    while True:
        # Recover persisted expiry immediately after startup, even with no online Worker.
        try:
            await sweep_once(suite_cursor=suite_cursor)
        except Exception as exc:
            _log_failure(exc)
        await asyncio.sleep(5)


async def recover_debug_cleanup_once(session_factory=AsyncSessionLocal, *, cursors=None) -> None:
    """Isolate recovery failures between API and UI debug runs."""
    from testing_agent.services.live_debug_cleanup import (
        recover_api_debug_runs,
        recover_ui_debug_runs,
    )

    for domain, recover in (("api", recover_api_debug_runs), ("ui", recover_ui_debug_runs)):
        try:
            async with session_factory() as session:
                await recover(session, cursor=cursors[domain] if cursors else None)
        except Exception as exc:
            _log_failure(exc, f"debug-cleanup-{domain}")


async def monitor_debug_cleanup() -> None:
    """Recover transient debug cleanup independently of the lease sweeper."""
    from testing_agent.services.live_debug_cleanup import DebugCleanupCursor

    cursors = {domain: DebugCleanupCursor() for domain in ("api", "ui")}
    while True:
        await recover_debug_cleanup_once(cursors=cursors)
        await asyncio.sleep(5)


def _log_failure(exc: Exception, domain: str | None = None) -> None:
    trace = safe_exception_trace(exc)
    fields: dict[str, object] = {"error_type": type(exc).__name__, "stack_trace": trace}
    if domain is not None:
        fields["task_domain"] = domain
    event = f"Worker lease sweep failed for {domain}" if domain else "Worker lease sweep failed"
    logger.error(
        "%s (%s); retrying next interval: %s",
        event,
        type(exc).__name__,
        trace,
        extra=fields,
    )


@asynccontextmanager
async def background_jobs(settings: Settings | None) -> AsyncIterator[None]:
    """Run exactly the same supervised loops in combined and scheduler modes."""
    from testing_agent.services.file_cleanup import monitor_files
    from testing_agent.services.ldap_reconcile import monitor_ldap
    from testing_agent.services.perf_archive import monitor_reports
    from testing_agent.services.sprint_metrics_scheduler import monitor_daily_metrics

    async with asyncio.TaskGroup() as group:
        tasks = [
            group.create_task(monitor_ldap(AsyncSessionLocal), name="ldap"),
            group.create_task(monitor_daily_metrics(), name="daily_metrics"),
            group.create_task(monitor_files(), name="files"),
            group.create_task(monitor(), name="leases"),
            group.create_task(monitor_debug_cleanup(), name="debug_cleanup"),
        ]
        if settings:
            from testing_agent.services.agent_access import monitor_agent_history

            tasks.append(
                group.create_task(monitor_agent_history(AsyncSessionLocal), name="agent_retention")
            )
        if settings and settings.s3.enabled:
            tasks.append(
                group.create_task(monitor_reports(AsyncSessionLocal, settings), name="reports")
            )
        logger.info("Background jobs started: %s", [task.get_name() for task in tasks])
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()


@asynccontextmanager
async def lifespan(app) -> AsyncIterator[None]:
    from testing_agent.services.test_run_notifications import close_notification_clients

    try:
        if app and not app.state.background_enabled:
            yield
        else:
            # An embedded app with an overridden session must never archive from the default DB.
            settings = (
                app.state.settings if app and get_session not in app.dependency_overrides else None
            )
            async with background_jobs(settings):
                yield
    finally:
        await close_notification_clients()
