"""Run scheduled jobs only while this instance owns the election connection."""

import asyncio
import logging

from testing_agent.core.config import Settings
from testing_agent.core.http_diagnostics import safe_exception_trace
from testing_agent.db.scheduler import LeadershipLost, election, owns_lock

logger = logging.getLogger(__name__)


async def supervise(settings: Settings, stop: asyncio.Event) -> None:
    from testing_agent.services.worker_lease_monitor import background_jobs

    if settings.database_url.startswith("sqlite"):
        async with background_jobs(settings):
            await stop.wait()
        return
    while not stop.is_set():
        try:
            async with election(settings.database_url) as term:
                if term and not stop.is_set():
                    logger.info("Scheduler elected")
                    async with background_jobs(settings):
                        while not stop.is_set():
                            await pause(stop)
                            if not stop.is_set() and not await owns_lock(*term):
                                raise LeadershipLost()
        except Exception as exc:
            logger.error("Scheduler term ended: %s", safe_exception_trace(exc))
        await pause(stop)


async def pause(stop: asyncio.Event) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=3)
    except TimeoutError:
        pass
