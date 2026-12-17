"""Bounded periodic cleanup; never logs object URLs or credentials."""

import asyncio
import logging

from testing_agent.core.config import get_settings
from testing_agent.core.http_diagnostics import safe_exception_trace
from testing_agent.db.session import AsyncSessionLocal
from testing_agent.services.integration_maintenance import IntegrationHistoryMaintenance
from testing_agent.services.integration_observation import IntegrationObservation
from testing_agent.services.stored_file import StoredFileService

logger = logging.getLogger(__name__)


async def _catch_up_receipts(maintenance: IntegrationHistoryMaintenance, first: int) -> int:
    """After the initial commit, spend at most four more transactions on a full batch."""
    count = total = first
    for _ in range(4):
        if count < maintenance.settings.maintenance_batch_size:
            break
        count = await maintenance.prune_claim_receipts()
        await maintenance.session.commit()
        total += count
    return total


async def monitor_files() -> None:
    while True:
        await asyncio.sleep(300)
        settings = get_settings()
        try:
            async with AsyncSessionLocal() as session:
                if settings.s3.enabled:
                    result = await StoredFileService(session, settings.s3).cleanup()
                    if result["failed"]:
                        logger.warning("File cleanup: %s failed; will retry", result["failed"])
                maintenance = IntegrationHistoryMaintenance(session, settings.integration_execution)
                history = await maintenance.compact()
                workers_removed = await IntegrationObservation(session, settings).prune()
                await session.commit()
                pruned = await _catch_up_receipts(maintenance, history["prunedReceipts"])
                logger.info(
                    "Integration history cleanup: compacted=%s backlog=%s "
                    "workers_removed=%s receipts=%s",
                    history["compacted"],
                    history["backlog"],
                    workers_removed,
                    pruned,
                )
        except Exception as exc:
            logger.warning(
                "File cleanup failed (%s); will retry: %s",
                type(exc).__name__,
                safe_exception_trace(exc),
            )
