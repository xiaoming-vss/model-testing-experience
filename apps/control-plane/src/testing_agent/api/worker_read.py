"""Parse protected Worker read identities without losing repeated fields."""

from fastapi import Request

from testing_agent.core.errors import ErrBadRequest
from testing_agent.core.worker_identity import (
    TASK_ID_LIMIT,
    WORKER_ID_LIMIT,
    require_identity_value,
)
from testing_agent.services.worker_domains.read_access import ReadIdentity


def single_identity_value(values: list[str], limit: int) -> str | None:
    if not values:
        return None
    if len(values) != 1:
        raise ErrBadRequest()
    return require_identity_value(values[0], limit)


def _identity_field(request: Request, header: str, query: str, limit: int) -> str | None:
    first = single_identity_value(request.headers.getlist(header), limit)
    second = single_identity_value(request.query_params.getlist(query), limit)
    if first is not None and second is not None and first != second:
        raise ErrBadRequest()
    return first if first is not None else second


def _read_identity(request: Request, *, ai: bool) -> ReadIdentity | None:
    other_header, other_query = ("X-Run-Id", "runId") if ai else ("X-Attempt-Id", "attemptId")
    if (
        other_header in request.headers
        or other_query in request.query_params
        or any(
            key.lower().replace("-", "").replace("_", "")
            in {"leaseproof", "workerleaseproof", "xworkerleaseproof"}
            for key in request.query_params
        )
    ):
        raise ErrBadRequest()
    worker = _identity_field(request, "X-Worker-Id", "workerId", WORKER_ID_LIMIT)
    header, query = ("X-Attempt-Id", "attemptId") if ai else ("X-Run-Id", "runId")
    run = _identity_field(request, header, query, TASK_ID_LIMIT)
    proof = single_identity_value(request.headers.getlist("X-Worker-Lease-Proof"), 100)
    if worker is None and run is None and proof is None:
        return None
    if worker is None or run is None:
        raise ErrBadRequest()
    return ReadIdentity(worker, run, proof)


def ai_read_identity(request: Request) -> ReadIdentity | None:
    return _read_identity(request, ai=True)


def execution_read_identity(request: Request) -> ReadIdentity | None:
    return _read_identity(request, ai=False)
