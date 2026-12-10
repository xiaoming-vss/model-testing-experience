"""Identity and live-lease checks for sensitive Worker inputs."""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime

from testing_agent.core.errors import ErrBadRequest, ErrForbidden, ErrWorkerLeaseLost
from testing_agent.core.utc import as_utc
from testing_agent.core.worker_protocol import WORKER_PROTOCOL_LOGGER, WorkerProtocolSettings
from testing_agent.models.worker_task import WorkerTask

logger = logging.getLogger(WORKER_PROTOCOL_LOGGER)


@dataclass(frozen=True, slots=True)
class ReadIdentity:
    worker_id: str
    run_id: str
    proof: str | None = field(default=None, repr=False)


def lease_binding(task: WorkerTask) -> tuple[str, int, str, str, str]:
    return task.domain, task.id, task.task_id, task.run_id, task.worker_id


def ensure_read_lease(task: WorkerTask, *, now: datetime | None = None) -> None:
    expires = task.lease_expires_at
    if (
        task.status not in {"claimed", "running"}
        or expires is None
        or as_utc(expires) <= (now if now is not None else datetime.now(UTC))
    ):
        raise ErrWorkerLeaseLost()


def check_read_protocol(
    domain: str, identity: ReadIdentity | None, protocol: WorkerProtocolSettings
) -> None:
    if identity is not None and identity.proof is not None:
        return
    reason = "identity_missing" if identity is None else "proof_missing"
    logger.info(
        '{"metric":"worker_legacy_read_total","increment":1,"domain":"%s","reason":"%s"}',
        domain,
        reason,
    )
    if protocol.strict_reads:
        raise ErrBadRequest()


def authorize_read_lease(
    task: WorkerTask, identity: ReadIdentity | None, protocol: WorkerProtocolSettings
) -> None:
    if identity is not None:
        if not task.worker_id and task.status == "pending":
            raise ErrWorkerLeaseLost()
        if task.worker_id != identity.worker_id:
            raise ErrForbidden()
        if task.run_id != identity.run_id:
            raise ErrWorkerLeaseLost()
        if identity.proof is not None and not protocol.verifies(
            identity.proof, lease_binding(task)
        ):
            raise ErrForbidden()
    if not task.worker_id:
        raise ErrWorkerLeaseLost()
    ensure_read_lease(task)
