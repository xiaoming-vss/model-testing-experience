"""Keep claim-scoped read authorization separate from file and storage clients."""

from __future__ import annotations

import asyncio
import hashlib
import posixpath
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

import httpx

from testing_agent_ai_worker.agent.cancellation import LeaseLostError
from testing_agent_ai_worker.config.models import AI_WORKER_TASKS_PATH
from testing_agent_ai_worker.platform.http_client import (
    PlatformHttpClient,
    _request_trace,
    await_http,
    lease_rejected,
    retryable,
)
from testing_agent_ai_worker.platform.task_paths import task_segment

_HTTP_ORIGIN = re.compile(r"https?://[^/?#]+", re.IGNORECASE)
_GITLAB_CREDENTIAL_PATH = re.compile(
    rf"{AI_WORKER_TASKS_PATH}/.+/gitlab-credentials(?=/?(?:[?#]|$))"
)


def identity_valid(value: str, maximum: int) -> bool:
    return (
        0 < len(value) <= maximum
        and value == value.strip(" ")
        and all(" " <= char <= "~" and char != "," for char in value)
    )


@dataclass(frozen=True)
class TaskReadLease:
    worker_id: str
    attempt_id: str
    proof: str | None = field(repr=False)
    deadline: Callable[[], float]
    on_loss: Callable[[str], None] = lambda _: None
    stopped: Callable[[], bool] = lambda: False
    wait: Callable[[float], bool] | None = None

    def authorization(self) -> dict[str, str]:
        if not (identity_valid(self.worker_id, 120) and identity_valid(self.attempt_id, 64)):
            return {}
        headers = {"X-Worker-Id": self.worker_id, "X-Attempt-Id": self.attempt_id}
        if self.proof is not None:
            headers["X-Worker-Lease-Proof"] = self.proof
        return headers

    def ensure_active(self) -> None:
        if self.stopped() or time.monotonic() >= self.deadline():
            self.lose("input_read_window_expired")

    def lose(self, reason: str) -> None:
        self.on_loss(reason)
        raise LeaseLostError from None

    def backoff(self, delay: float) -> None:
        if self.wait is None:
            time.sleep(delay)
        elif self.wait(delay):
            self.lose("input_read_stopped")


_lease: ContextVar[TaskReadLease | None] = ContextVar("task_read_lease", default=None)


@contextmanager
def bind_task_reads(lease: TaskReadLease) -> Iterator[None]:
    token = _lease.set(lease)
    try:
        yield
    finally:
        _lease.reset(token)


def post_task_input(
    client: PlatformHttpClient, path: str, body: dict[str, Any]
) -> dict[str, Any] | None:
    """Submit once under the current lease. A lost replay receipt must never start another run."""
    lease = _lease.get()
    if lease is None:
        return client.post(path, body)
    lease.ensure_active()
    try:
        result = client.post(
            path,
            body,
            headers=lease.authorization(),
            deadline_monotonic=lease.deadline(),
            stopped=lease.stopped,
        )
    except httpx.HTTPStatusError as exc:
        if lease_rejected(exc):
            lease.lose(f"input_post_rejected status={exc.response.status_code}")
        raise
    lease.ensure_active()
    return result


def post_optional_preview(
    client: PlatformHttpClient, path: str, body: dict[str, Any]
) -> dict[str, Any] | None:
    """Best-effort POST for live preview; never loses or cancels the task lease."""
    lease = _lease.get()
    try:
        if lease is None:
            return client.post(path, body)
        return client.post(path, body, headers=lease.authorization())
    except (httpx.HTTPError, ValueError, OSError, RuntimeError):
        return None


def read_task_input(
    client: PlatformHttpClient, path: str, *, cutoff: float | None = None
) -> dict[str, Any] | None:
    lease = _lease.get()
    if lease is None:
        return client.get(path)
    cutoff = lease.deadline() if cutoff is None else cutoff
    for attempt in range(3):
        lease.ensure_active()
        try:
            payload = client.get(
                path,
                headers=lease.authorization(),
                deadline_monotonic=cutoff,
                stopped=lease.stopped,
            )
        except httpx.HTTPError as exc:
            if lease_rejected(exc):
                assert isinstance(exc, httpx.HTTPStatusError)
                lease.lose(f"input_read_rejected status={exc.response.status_code}")
            lease.ensure_active()
            delay = 0.5 * (attempt + 1)
            if not retryable(exc) or attempt == 2 or time.monotonic() + delay >= cutoff:
                raise
            lease.backoff(delay)
        else:
            lease.ensure_active()
            if time.monotonic() >= cutoff:
                raise httpx.TimeoutException("Task input read deadline exceeded")
            return payload
    raise AssertionError("task input retry loop exhausted")


def read_gitlab_credentials(
    client: PlatformHttpClient, path: str, *, task_id: str
) -> dict[str, Any] | None:
    parsed = client.validate_platform_url(path)
    absolute = _HTTP_ORIGIN.match(path)
    origin = absolute.group() if absolute is not None else ""
    raw_route = path[len(origin) :]
    if not raw_route.startswith("/"):
        raw_route = "/" + raw_route
    prefix, suffix = f"{AI_WORKER_TASKS_PATH}/", "/gitlab-credentials"
    expected = f"{prefix}{task_id}{suffix}"
    # Older snapshots interpolate the ID before URI encoding. Match the whole
    # stock route to the claimed ID, including any literal query or fragment delimiters.
    if raw_route == expected and "/" not in task_id:
        return read_task_input(client, f"{origin}{prefix}{task_segment(task_id)}{suffix}")

    # Also recognize fixed hints under a normalized URL prefix. A custom
    # endpoint's query can mention the stock route without being a stock hint.
    parsed_path = b"/" + parsed.raw_path.partition(b"?")[0].lstrip(b"/")
    parsed_route = unquote(posixpath.normpath(parsed_path))
    marker = re.search(r"[?#]", raw_route)
    path_end = marker.start() if marker is not None else len(raw_route)
    raw_path, tail = raw_route[:path_end], raw_route[path_end:]
    fixed = (
        raw_route == expected
        or _GITLAB_CREDENTIAL_PATH.match(raw_route)
        or _GITLAB_CREDENTIAL_PATH.match(parsed_route + tail)
        or (parsed_route.startswith(prefix) and parsed_route.endswith(suffix))
    )
    if fixed and (
        parsed_route != expected or unquote(raw_path) != expected or "/" in task_id or "#" in tail
    ):
        raise ValueError("GitLab credential route does not match the claimed task")
    return read_task_input(client, path)


def read_requirement_document(client: PlatformHttpClient, path: str) -> bytes:
    lease = _lease.get()
    if lease is None:
        return client.get_signed_file_bytes(path)
    cutoff = lease.deadline()
    for attempt in range(3):
        ticket = read_task_input(client, path, cutoff=cutoff)
        if not ticket:
            raise ValueError("Expected requirement document download ticket")
        try:
            data = await_http(
                lambda: _download_document(ticket, cutoff, client.timeout_seconds, lease.stopped),
                cutoff,
                lease.stopped,
            )
        except httpx.HTTPError as error:
            lease.ensure_active()
            retry_ticket = isinstance(
                error, httpx.HTTPStatusError
            ) and error.response.status_code in {403, 408}
            delay = 0.5 * (attempt + 1)
            if (
                attempt == 2
                or time.monotonic() + delay >= cutoff
                or not (retryable(error) or retry_ticket)
            ):
                raise ValueError("Requirement document download failed") from None
            lease.backoff(delay)
        else:
            lease.ensure_active()
            return data
    raise AssertionError("document download retry loop exhausted")


async def _download_document(
    ticket: dict[str, Any], cutoff: float, timeout: float, stopped: Callable[[], bool]
) -> bytes:
    url = httpx.URL(ticket["url"])
    size, expected_digest = ticket["size"], ticket["sha256"]
    if url.scheme not in {"http", "https"} or not url.host or url.userinfo:
        raise ValueError("Invalid object storage URL")
    remaining = min(timeout, cutoff - time.monotonic())
    if remaining <= 0 or stopped():
        raise TimeoutError
    async with asyncio.timeout(remaining):
        async with httpx.AsyncClient(timeout=remaining, follow_redirects=False) as storage:
            async with storage.stream(
                "GET", url, extensions={"trace": _request_trace(cutoff, "GET", stopped)}
            ) as response:
                response.raise_for_status()
                digest = hashlib.sha256()
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(content) + len(chunk) > size:
                        raise ValueError("Object size mismatch")
                    digest.update(chunk)
                    content.extend(chunk)
    if len(content) != size or digest.hexdigest() != expected_digest:
        raise ValueError("Object checksum mismatch")
    return bytes(content)
