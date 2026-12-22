import asyncio
import logging
import time

from testing_agent_integration_worker.core.errors import ControlPlaneError

logger = logging.getLogger(__name__)


async def maintain_lease(control_plane, execution, interval, progress) -> None:
    lease_seconds = execution.claim.lease_seconds
    while execution.window.alive():
        remaining = execution.window.deadline - execution.window.clock()
        await asyncio.sleep(min(interval, lease_seconds / 3, remaining / 2))
        if not execution.window.alive():
            return
        started = time.monotonic()
        try:
            async with asyncio.timeout(execution.window.deadline - execution.window.clock()):
                lease_seconds = await control_plane.heartbeat(
                    execution.claim.job_id, execution.claim.identity()
                )
            if not execution.window.renew(started, lease_seconds):
                return
        except (ControlPlaneError, TimeoutError) as error:
            status = error.status if isinstance(error, ControlPlaneError) else 0
            logger.warning("Lease lost job=%s status=%s", execution.claim.job_id, status)
            execution.window.lost = True
            execution.window.stopped = True
        try:
            progress()
        except OSError as error:
            logger.warning(
                "Health update failed job=%s error=%s", execution.claim.job_id, type(error).__name__
            )
