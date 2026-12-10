"""Value constraints shared by V1 Worker claims and follow-up requests."""

from testing_agent.core.errors import ErrBadRequest

WORKER_ID_LIMIT = 120
TASK_ID_LIMIT = 64


def require_identity_value(value: str, limit: int) -> str:
    if (
        not value
        or value != value.strip()
        or len(value) > limit
        or "," in value
        or not value.isascii()
        or not value.isprintable()
    ):
        raise ErrBadRequest()
    return value
