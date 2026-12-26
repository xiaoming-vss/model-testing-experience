"""Transient Redis Pub/Sub & SSE transport for recorded UI live preview.

Frames and step events live only in short-lived encrypted Redis keys and Pub/Sub;
they are never persisted to MySQL or S3, and any transport failure degrades silently
without affecting recording or replay execution.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import suppress
from typing import Any
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis
from redis.exceptions import RedisError

from testing_agent.core.config import get_settings
from testing_agent.core.errors import ErrNotFound
from testing_agent.db.session import AsyncSessionLocal
from testing_agent.repositories.direct_attempt_view import recorded_ui_attempt_access
from testing_agent.schemas.ui_recorded_live import UiRecordedLivePreviewRequest
from testing_agent.services.integration_credentials import IntegrationCredentialCipher
from testing_agent.services.project_access import require_project_id
from testing_agent.services.test_run_notifications import notification_client

logger = logging.getLogger(__name__)

_CACHE_TTL_SECONDS = 120
_COMPLETED_TTL_SECONDS = 10
_MAX_CACHED_STEPS = 120
_ACTIVE_INTERVAL_MS = 250
_IDLE_INTERVAL_MS = 3000
_HEARTBEAT_TIMEOUT_SECONDS = 10
_REAUTHORIZE_INTERVAL_SECONDS = 60


def _channel_key(attempt_id: str) -> str:
    return f"mtx:ui-live:channel:{attempt_id}"


def _state_key(attempt_id: str) -> str:
    return f"mtx:ui-live:state:{attempt_id}"


def _frame_key(attempt_id: str) -> str:
    return f"mtx:ui-live:frame:{attempt_id}"


_UUID_SEGMENT = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE
)
_TOKEN_SEGMENT = re.compile(r"^[A-Za-z0-9._~-]{32,}$")


def _sanitize_path(path: str) -> str:
    if not path:
        return ""
    segments: list[str] = []
    for seg in path.split("/"):
        if seg and not _UUID_SEGMENT.fullmatch(seg) and _TOKEN_SEGMENT.fullmatch(seg):
            segments.append("<redacted>")
        else:
            segments.append(seg)
    return "/".join(segments)


def _sanitize_url(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    try:
        parsed = urlsplit(text)
    except ValueError:
        return ""
    if parsed.scheme in {"http", "https"} and parsed.hostname:
        host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
        port = f":{parsed.port}" if parsed.port is not None else ""
        return f"{parsed.scheme}://{host}{port}{_sanitize_path(parsed.path)}"[:512]
    return ""


def _cipher() -> IntegrationCredentialCipher:
    return IntegrationCredentialCipher(get_settings().integration_key)


def _encrypt_json(cipher: IntegrationCredentialCipher, data: dict[str, Any]) -> str:
    return cipher.encrypt(json.dumps(data, ensure_ascii=False))


def _decrypt_json(
    cipher: IntegrationCredentialCipher, raw: bytes | str | None
) -> dict[str, Any] | None:
    if not raw:
        return None
    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    try:
        decoded = json.loads(cipher.decrypt(text))
    except (ValueError, TypeError):
        return None
    return decoded if isinstance(decoded, dict) else None


def _default_state(attempt_id: str) -> dict[str, Any]:
    return {
        "attemptId": attempt_id,
        "active": True,
        "phase": "launching",
        "caseIndex": 0,
        "totalCases": 0,
        "functionCaseId": "",
        "functionCaseTitle": "",
        "repairRound": 0,
        "message": "",
        "currentUrl": "",
        "viewport": None,
        "activeStep": None,
        "steps": [],
    }


def _merge_step(steps: list[dict[str, Any]], incoming: dict[str, Any]) -> list[dict[str, Any]]:
    key = (
        incoming.get("phase"),
        incoming.get("functionCaseId"),
        incoming.get("repairRound", 0),
        incoming.get("stepOrder"),
    )
    merged = list(steps)
    for idx in range(len(merged) - 1, -1, -1):
        item = merged[idx]
        if (
            item.get("phase"),
            item.get("functionCaseId"),
            item.get("repairRound", 0),
            item.get("stepOrder"),
        ) == key:
            merged[idx] = {**item, **incoming}
            return merged[-_MAX_CACHED_STEPS:]
    merged.append(incoming)
    return merged[-_MAX_CACHED_STEPS:]


async def publish_recorded_live_preview(
    attempt_id: str, payload: UiRecordedLivePreviewRequest
) -> dict[str, Any]:
    """Store latest encrypted state/frame in Redis and fan out to active SSE viewers."""
    url = get_settings().test_run_redis_url
    if not url or not attempt_id:
        return {"hasViewers": False, "suggestedIntervalMs": _IDLE_INTERVAL_MS}

    client = notification_client(url, 2)
    channel = _channel_key(attempt_id)
    now = time.time()
    try:
        counts = await client.pubsub_numsub(channel)
        has_viewers = bool(counts and counts[0][1])
        suggested = _ACTIVE_INTERVAL_MS if has_viewers else _IDLE_INTERVAL_MS
        cipher = _cipher()

        if payload.kind == "frame" and payload.frame is not None:
            event_data = payload.frame.model_dump(by_alias=True)
            event_data["currentUrl"] = _sanitize_url(event_data.get("currentUrl", ""))
            event_data["ts"] = event_data.get("ts") or now
            ciphertext = await asyncio.to_thread(_encrypt_json, cipher, event_data)
            async with client.pipeline(transaction=False) as pipe:
                pipe.set(_frame_key(attempt_id), ciphertext, ex=_CACHE_TTL_SECONDS)
                if has_viewers:
                    pipe.publish(
                        channel,
                        json.dumps({"event": "frame", "ciphertext": ciphertext}),
                    )
                await pipe.execute()
            return {"hasViewers": has_viewers, "suggestedIntervalMs": suggested}

        raw_state = await client.get(_state_key(attempt_id))
        state = await asyncio.to_thread(_decrypt_json, cipher, raw_state) or _default_state(
            attempt_id
        )

        if payload.kind == "phase" and payload.phase is not None:
            event_data = payload.phase.model_dump(by_alias=True)
            event_data["ts"] = event_data.get("ts") or now
            state.update(
                phase=event_data["phase"],
                caseIndex=event_data["caseIndex"],
                totalCases=event_data["totalCases"],
                functionCaseId=event_data["functionCaseId"],
                functionCaseTitle=event_data["functionCaseTitle"],
                repairRound=event_data["repairRound"],
                message=event_data["message"],
            )
            if event_data["phase"] in {"launching", "replaying", "repairing"}:
                state["activeStep"] = None
            state_ct = await asyncio.to_thread(_encrypt_json, cipher, state)
            event_ct = await asyncio.to_thread(_encrypt_json, cipher, event_data)
            async with client.pipeline(transaction=False) as pipe:
                pipe.set(_state_key(attempt_id), state_ct, ex=_CACHE_TTL_SECONDS)
                if has_viewers:
                    pipe.publish(channel, json.dumps({"event": "phase", "ciphertext": event_ct}))
                await pipe.execute()
        elif payload.kind == "step" and payload.step is not None:
            event_data = payload.step.model_dump(by_alias=True)
            event_data["ts"] = event_data.get("ts") or now
            if event_data.get("masked"):
                event_data["displayValue"] = "••••"
            state["steps"] = _merge_step(state.get("steps") or [], event_data)
            state["activeStep"] = event_data
            if event_data.get("viewport"):
                state["viewport"] = event_data["viewport"]
            state_ct = await asyncio.to_thread(_encrypt_json, cipher, state)
            event_ct = await asyncio.to_thread(_encrypt_json, cipher, event_data)
            async with client.pipeline(transaction=False) as pipe:
                pipe.set(_state_key(attempt_id), state_ct, ex=_CACHE_TTL_SECONDS)
                if has_viewers:
                    pipe.publish(channel, json.dumps({"event": "step", "ciphertext": event_ct}))
                await pipe.execute()
        elif payload.kind == "completed":
            event_data = {"attemptId": attempt_id, "status": payload.status or "completed"}
            state["active"] = False
            state_ct = await asyncio.to_thread(_encrypt_json, cipher, state)
            event_ct = await asyncio.to_thread(_encrypt_json, cipher, event_data)
            async with client.pipeline(transaction=False) as pipe:
                pipe.set(_state_key(attempt_id), state_ct, ex=_COMPLETED_TTL_SECONDS)
                pipe.delete(_frame_key(attempt_id))
                pipe.publish(channel, json.dumps({"event": "completed", "ciphertext": event_ct}))
                await pipe.execute()
        return {"hasViewers": has_viewers, "suggestedIntervalMs": suggested}
    except (RedisError, OSError, TimeoutError, ValueError):
        logger.warning("UI live preview publish degraded for attempt_id=%s", attempt_id)
        return {"hasViewers": False, "suggestedIntervalMs": _IDLE_INTERVAL_MS}


async def publish_recorded_live_completed(attempt_id: str, status: str) -> None:
    """Notify subscribed viewers that the recorded attempt reached a terminal state."""
    await publish_recorded_live_preview(
        attempt_id, UiRecordedLivePreviewRequest(kind="completed", status=status)
    )


async def stream_recorded_live_preview(
    request: Request,
    attempt_id: str,
    *,
    initial_active: bool,
    reauthorize: Callable[[], Awaitable[bool | None]] | None = None,
) -> StreamingResponse:
    """Open an authenticated SSE stream for an active recorded UI generation attempt."""
    url = request.app.state.settings.test_run_redis_url
    if not url:
        raise HTTPException(status_code=503, detail="Realtime live preview unavailable")

    client = Redis.from_url(url, socket_connect_timeout=1, socket_timeout=120)
    pubsub = client.pubsub()
    channel = _channel_key(attempt_id)
    try:
        await pubsub.subscribe(channel)
        ack = await pubsub.get_message(ignore_subscribe_messages=False, timeout=3)
        if not ack or ack.get("type") != "subscribe":
            raise TimeoutError("Redis subscription was not acknowledged")
    except (RedisError, OSError, TimeoutError):
        with suppress(RedisError, OSError, TimeoutError):
            await pubsub.aclose()
            await client.aclose()
        raise HTTPException(status_code=503, detail="Realtime live preview unavailable") from None

    async def events() -> AsyncIterator[str]:
        try:
            cipher = IntegrationCredentialCipher(request.app.state.settings.integration_key)
            raw_state, raw_frame = await client.mget(_state_key(attempt_id), _frame_key(attempt_id))
            state = await asyncio.to_thread(_decrypt_json, cipher, raw_state) or _default_state(
                attempt_id
            )
            frame = await asyncio.to_thread(_decrypt_json, cipher, raw_frame)
            state["active"] = initial_active and bool(state.get("active", True))
            if frame:
                state["frame"] = frame
                if frame.get("currentUrl"):
                    state["currentUrl"] = frame["currentUrl"]
            yield "event: snapshot\ndata: " + json.dumps(state, ensure_ascii=False) + "\n\n"
            if not state["active"]:
                yield (
                    "event: completed\ndata: "
                    + json.dumps({"attemptId": attempt_id, "status": "completed"})
                    + "\n\n"
                )
                return

            next_auth = time.monotonic() + _REAUTHORIZE_INTERVAL_SECONDS
            while not await request.is_disconnected():
                if reauthorize is not None and time.monotonic() >= next_auth:
                    still_active = await reauthorize()
                    if still_active is False:
                        yield (
                            "event: completed\ndata: "
                            + json.dumps({"attemptId": attempt_id, "status": "completed"})
                            + "\n\n"
                        )
                        return
                    next_auth = time.monotonic() + _REAUTHORIZE_INTERVAL_SECONDS
                message = await pubsub.get_message(
                    ignore_subscribe_messages=True, timeout=_HEARTBEAT_TIMEOUT_SECONDS
                )
                if not message:
                    yield ": heartbeat\n\n"
                    await asyncio.sleep(0.05)
                    continue
                try:
                    envelope = json.loads(message.get("data"))
                except (TypeError, ValueError):
                    continue
                event_name = envelope.get("event")
                if event_name not in {"frame", "phase", "step", "completed"}:
                    continue
                decoded = await asyncio.to_thread(_decrypt_json, cipher, envelope.get("ciphertext"))
                if decoded is None:
                    continue
                yield (
                    f"event: {event_name}\ndata: "
                    + json.dumps(decoded, ensure_ascii=False)
                    + "\n\n"
                )
                if event_name == "completed":
                    return
        except Exception:
            return
        finally:
            with suppress(RedisError, OSError, TimeoutError):
                await pubsub.aclose()
                await client.aclose()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


async def authorize_and_stream_recorded_ui_live(
    service: Any,
    requirement_id: str,
    attempt_id: str,
    request: Request,
    user_id: str,
) -> StreamingResponse:
    """Authorize read access, release request DB session, and stream live preview SSE."""
    session = service.repository.session
    access = await recorded_ui_attempt_access(session, requirement_id, attempt_id)
    if access is None:
        raise ErrNotFound()
    project_id, is_active = access
    await require_project_id(session, user_id, project_id, "read")
    await session.rollback()

    async def reauthorize() -> bool:
        async with AsyncSessionLocal() as db:
            await require_project_id(db, user_id, project_id, "read")
            refreshed = await recorded_ui_attempt_access(db, requirement_id, attempt_id)
            return bool(refreshed and refreshed[1])

    return await stream_recorded_live_preview(
        request, attempt_id, initial_active=is_active, reauthorize=reauthorize
    )
