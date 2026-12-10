"""Decode the checkpoint wire format before schema validation can collapse JSON keys."""

import json
import re
from typing import Any

from fastapi import Request
from pydantic import ValidationError

from testing_agent.api.worker_read import single_identity_value
from testing_agent.core.errors import ErrBadRequest
from testing_agent.core.worker_identity import (
    TASK_ID_LIMIT,
    WORKER_ID_LIMIT,
    require_identity_value,
)
from testing_agent.domain.checkpoint_receipt import checkpoint_digest
from testing_agent.schemas.workers import AiCheckpointRequest, WorkerProgressRequest


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError()
        result[key] = value
    return result


async def checkpoint_body(request: Request) -> AiCheckpointRequest:
    try:
        raw = (await request.body()).decode("utf-8")
        data = json.loads(raw, object_pairs_hook=_unique_json_object)
        body = AiCheckpointRequest.model_validate(data)
    except (ValueError, ValidationError, RecursionError):
        raise ErrBadRequest() from None
    require_identity_value(body.worker_id, WORKER_ID_LIMIT)
    require_identity_value(body.attempt_id, TASK_ID_LIMIT)
    require_identity_value(body.task_id, TASK_ID_LIMIT)
    return body


async def legacy_checkpoint_digest(request: Request, body: WorkerProgressRequest) -> str | None:
    """Examine the old wire payload while leaving its usual decoded fields untouched."""
    config, summary = body.config_json, body.result_summary_json
    if (
        body.stage_status != "waiting_review"
        or not isinstance(config, dict)
        or (summary is not None and not isinstance(summary, dict))
    ):
        return None
    try:
        data = json.loads(await request.body(), object_pairs_hook=_unique_json_object)
        for name in ("configJson", "config_json", "resultSummaryJson", "result_summary_json"):
            value = data.get(name)
            # The AI request and the shared progress model each decode JSON text.
            for _ in range(2):
                if not isinstance(value, str) or not value.strip():
                    break
                value = json.loads(value, object_pairs_hook=_unique_json_object)
        return checkpoint_digest(config, summary)
    except (ValueError, TypeError, RecursionError):
        # Older clients retain their last-key-wins and JSON-text behavior.
        return None


def checkpoint_receipt_headers(request: Request) -> tuple[str, str, str]:
    worker = single_identity_value(request.headers.getlist("X-Worker-Id"), WORKER_ID_LIMIT)
    attempt = single_identity_value(request.headers.getlist("X-Attempt-Id"), TASK_ID_LIMIT)
    digest = single_identity_value(request.headers.getlist("X-Checkpoint-Digest"), 64)
    if not worker or not attempt or not digest or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ErrBadRequest()
    return worker, attempt, digest
