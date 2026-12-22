"""Deliver review candidates under their original lease and verify exact receipts."""

from __future__ import annotations

import hashlib
import logging
import math
import time
from collections.abc import Callable
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import AwareDatetime, BaseModel, Field

from testing_agent_ai_worker.agent.cancellation import LeaseLostError
from testing_agent_ai_worker.config.models import AI_WORKER_TASKS_PATH
from testing_agent_ai_worker.models.execution import TaskCheckpoint, TaskResult, TaskStatus
from testing_agent_ai_worker.models.task import Task
from testing_agent_ai_worker.platform.http_client import (
    PlatformHttpClient,
    RequestStartExpired,
    lease_rejected,
    retryable,
)
from testing_agent_ai_worker.platform.protocol_json import canonical_json, read_object
from testing_agent_ai_worker.platform.task_paths import task_path
from testing_agent_ai_worker.platform.task_reads import identity_valid
from testing_agent_ai_worker.worker.outbox import OUTBOX_VERSION, ResultOutbox, _ScopedOutbox

LOGGER = logging.getLogger(__name__)
CHECKPOINT_PATH = f"{AI_WORKER_TASKS_PATH}/{{task_id}}/checkpoints/{{stage}}"
CHECKPOINT_STAGES = {
    "requirement_review",
    "requirement_analysis",
    "case_names",
    "interface_extract",
    "api_design",
    "perf_scenarios",
    "perf_plans",
    "ui_surface",
    "ui_design",
}
MAX_SEND_ATTEMPTS = 3
CONFLICT_CODE = 4191
VALIDATION_FAILURE = "检查点产物校验未通过"
PERSISTENCE_FAILURE = "检查点产物无法保存，交付已停止"


class CheckpointSaveError(BaseException):
    """Stop execution when a candidate cannot be durably staged."""


def checkpoint_digest(config: dict[str, Any], summary: dict[str, Any] | None) -> str:
    return hashlib.sha256(
        canonical_json({"configJson": config, "resultSummaryJson": summary})
    ).hexdigest()


class CheckpointEntry(BaseModel):
    task_id: str
    attempt_id: str
    stage: str
    mode: Literal["v1", "legacy"]
    config: dict[str, Any] | str
    summary: dict[str, Any] | str | None
    digest: str | None
    started_at: AwareDatetime
    state: Literal[
        "pending",
        "verify",
        "unknown",
        "expired",
        "rejected",
        "conflict",
        "validation_rejected",
        "failure_saved",
        "route_invalid",
    ] = "pending"
    sends: int = Field(default=0, strict=True, ge=0, le=MAX_SEND_ATTEMPTS)
    checked: bool = Field(default=False, strict=True)
    retry_at: float = Field(default=0.0, allow_inf_nan=False)
    status: int | None = None
    failed_at: AwareDatetime | None = None

    def matches_receipt(self, response: httpx.Response, *, query: bool = False) -> bool:
        if response.status_code != 200:
            return False
        try:
            body = read_object(response.content)
        except (ValueError, RecursionError):
            return False
        return (
            body.get("taskId") == self.task_id
            and body.get("attemptId") == self.attempt_id
            and body.get("stage") == self.stage
            and body.get("payloadDigest") == self.digest
            and body.get("accepted") is True
            and type(body.get("replayed")) is bool
            and (not query or body["replayed"] is True)
        )


class CheckpointOutbox(_ScopedOutbox):
    def __init__(
        self,
        directory: Path,
        *,
        client: PlatformHttpClient,
        worker_id: str,
        progress_path: str,
        results: ResultOutbox,
    ) -> None:
        super().__init__(
            directory,
            worker_id=worker_id,
            platform_url=client.base_url,
            endpoint_path=CHECKPOINT_PATH + "\n" + progress_path,
        )
        self.client = client
        self.progress_path = progress_path
        self.results = results

    def stage(
        self,
        task: Task,
        checkpoint: TaskCheckpoint,
        *,
        started_at: datetime,
        cutoff: float,
        locks: ExitStack,
        stopped: Callable[[], bool],
    ) -> tuple[Path, CheckpointEntry]:
        if (
            (task.worker_id and task.worker_id != self._worker_id)
            or checkpoint.task_id != task.task_id
            or checkpoint.attempt_id != task.attempt_id
            or checkpoint.current_stage not in CHECKPOINT_STAGES
            or (task.current_stage and task.current_stage != checkpoint.current_stage)
        ):
            raise ValueError("Checkpoint identity mismatch")
        config: dict[str, Any] | str = checkpoint.intermediate_json_text
        summary: dict[str, Any] | str | None = checkpoint.result_summary_json
        digest = None
        if task.checkpoint_delivery_v1:
            if not self._valid_identity(task.task_id, task.attempt_id):
                raise ValueError("Invalid checkpoint identity")
            config = read_object(checkpoint.intermediate_json_text)
            summary = (
                read_object(checkpoint.result_summary_json)
                if checkpoint.result_summary_json
                else None
            )
            if summary is not None and "_checkpointReceiptV1" in summary:
                raise ValueError("Reserved checkpoint summary key")
            digest = checkpoint_digest(config, summary)
        entry = CheckpointEntry(
            task_id=task.task_id,
            attempt_id=task.attempt_id,
            stage=checkpoint.current_stage,
            mode="v1" if task.checkpoint_delivery_v1 else "legacy",
            config=config,
            summary=summary,
            digest=digest,
            started_at=started_at,
        )
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory.mkdir(mode=0o700, exist_ok=True)
        path = self._path(entry)
        if not locks.enter_context(self._entry_lock(path, create=True)):
            raise LeaseLostError("Checkpoint is already owned by a delivery process")
        if any(path.with_suffix(suffix).exists() for suffix in (".json", ".expired", ".rejected")):
            raise LeaseLostError("Checkpoint already exists")
        if stopped() or time.monotonic() >= cutoff:
            entry.state = "expired"
        self._persist(path, entry, cutoff)
        return path, entry

    def _valid_identity(self, task_id: str, attempt_id: str) -> bool:
        return (
            identity_valid(self._worker_id, 120)
            and identity_valid(task_id, 64)
            and identity_valid(attempt_id, 64)
        )

    def _path(self, entry: CheckpointEntry) -> Path:
        identity = canonical_json(
            {"taskId": entry.task_id, "attemptId": entry.attempt_id, "stage": entry.stage}
        )
        return self.directory / f"{entry.stage}.{hashlib.sha256(identity).hexdigest()[:12]}.json"

    def _persist(self, path: Path, entry: CheckpointEntry, cutoff: float) -> None:
        self._write_entry(
            path,
            {
                "version": OUTBOX_VERSION,
                "workerId": self._worker_id,
                "platformIdentity": self._platform_identity,
                "clockIdentity": self._clock_identity,
                "leaseDeadlineMonotonic": cutoff,
                "leaseExpiresAt": (
                    datetime.now(UTC) + timedelta(seconds=cutoff - time.monotonic())
                ).isoformat(),
                "checkpoint": entry.model_dump(mode="json"),
            },
        )

    def _restore(self, path: Path) -> tuple[CheckpointEntry, float] | None:
        payload = read_object(path.read_bytes())
        if (
            self._clock_identity is None
            or payload.get("version") != OUTBOX_VERSION
            or payload.get("workerId") != self._worker_id
            or payload.get("platformIdentity") != self._platform_identity
        ):
            return None
        cutoff = self._local_lease_deadline(payload)
        if cutoff is None:
            return None
        entry = CheckpointEntry.model_validate(payload.get("checkpoint"))
        if entry.stage not in CHECKPOINT_STAGES or path != self._path(entry):
            raise ValueError("Invalid stored checkpoint identity")
        if entry.state == "validation_rejected" and entry.failed_at is None:
            raise ValueError("Stored checkpoint rejection is missing its event time")
        if entry.mode == "legacy" and (
            not isinstance(entry.config, str)
            or not isinstance(entry.summary, str)
            or entry.digest is not None
        ):
            raise ValueError("Invalid stored legacy checkpoint payload")
        if entry.mode == "v1" and (
            not self._valid_identity(entry.task_id, entry.attempt_id)
            or not isinstance(entry.config, dict)
            or (entry.summary is not None and not isinstance(entry.summary, dict))
            or (isinstance(entry.summary, dict) and "_checkpointReceiptV1" in entry.summary)
            or checkpoint_digest(entry.config, entry.summary) != entry.digest
        ):
            raise ValueError("Invalid stored checkpoint payload")
        return entry, cutoff

    def deliver(
        self,
        path: Path,
        entry: CheckpointEntry,
        cutoff: float,
        *,
        stopped: Callable[[], bool],
        wait: Callable[[float], bool] | None = None,
    ) -> None:
        """Caller owns the entry lock. Active tasks may wait for a bounded retry."""
        attempts = MAX_SEND_ATTEMPTS if entry.mode == "v1" else 1
        while entry.state == "pending":
            if stopped() and wait is None:
                return
            if stopped() or time.monotonic() >= cutoff or entry.sends >= attempts:
                if entry.sends:
                    entry.state = "verify" if entry.mode == "v1" else "unknown"
                else:
                    entry.state = "expired"
                self._persist(path, entry, cutoff)
                break
            delay = entry.retry_at - time.monotonic()
            if delay > 0:
                if wait is None:
                    return
                wait(min(delay, max(0.0, cutoff - time.monotonic())))
                continue
            entry.sends += 1
            entry.retry_at = time.monotonic() + 0.5 * entry.sends
            self._persist(path, entry, cutoff)
            if self._post(path, entry, cutoff, stopped):
                return
        if entry.state == "verify":
            # Only recovery waits on read-only receipt queries.
            if wait is not None or stopped():
                return
            if self._check_receipt(path, entry, cutoff):
                return
        if entry.state == "validation_rejected":
            if stopped() and wait is None:
                return
            if not stopped() and time.monotonic() < cutoff:
                assert entry.failed_at is not None
                self.results.save(
                    TaskResult(
                        task_id=entry.task_id,
                        attempt_id=entry.attempt_id,
                        status=TaskStatus.FAILED,
                        error_message=VALIDATION_FAILURE,
                        started_at=entry.started_at,
                        finished_at=entry.failed_at,
                    ),
                    lease_deadline=cutoff,
                    checkpoint_failure=True,
                )
                entry.state = "failure_saved"
            else:
                entry.state = "rejected"
            self._persist(path, entry, cutoff)
        suffix = ".expired" if entry.state == "expired" else ".rejected"
        path.replace(path.with_suffix(suffix))
        self._log(entry, entry.state)

    def _post(
        self, path: Path, entry: CheckpointEntry, cutoff: float, stopped: Callable[[], bool]
    ) -> bool:
        body = {
            "workerId": self._worker_id,
            "taskId": entry.task_id,
            "attemptId": entry.attempt_id,
            "configJson": entry.config,
            "resultSummaryJson": entry.summary,
        }
        v1 = entry.mode == "v1"
        try:
            if not v1:
                body.update(currentStage=entry.stage, stageStatus="waiting_review")
            url = self._url(entry) if v1 else task_path(self.progress_path, entry.task_id)
            response = self.client.request(
                "POST" if v1 else "PATCH",
                url,
                body=body,
                deadline_monotonic=cutoff,
                stopped=stopped,
                abandon_on_stop=True,
            )
        except RequestStartExpired:
            entry.state = "verify" if v1 else "unknown"
        except (ValueError, httpx.InvalidURL):
            entry.state = "route_invalid"
        except httpx.HTTPError as error:
            status = (
                error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None
            )
            entry.status = status
            if status in {400, 422}:
                entry.state = "validation_rejected"
                entry.failed_at = datetime.now(UTC)
                if stopped():
                    entry.state = "rejected"
            elif status == 409 and _is_conflict(error):
                entry.state = "conflict"
            elif lease_rejected(error):
                entry.state = (
                    "verify"
                    if v1 and (status == 404 or (status == 409 and entry.sends > 1))
                    else "rejected"
                )
            elif v1 and retryable(error) and not stopped():
                entry.retry_at = time.monotonic() + _retry_delay(error, entry.sends)
                if entry.retry_at >= cutoff or entry.sends >= MAX_SEND_ATTEMPTS:
                    entry.state = "verify"
            else:
                entry.state = "verify" if v1 else "unknown"
        else:
            if (v1 and entry.matches_receipt(response)) or (not v1 and response.status_code == 204):
                path.unlink()
                self._log(entry, "delivered")
                return True
            entry.state = "verify" if v1 else "unknown"
        self._persist(path, entry, cutoff)
        return False

    def _check_receipt(self, path: Path, entry: CheckpointEntry, cutoff: float) -> bool:
        entry.state = "unknown"
        if entry.checked or entry.digest is None:
            self._persist(path, entry, cutoff)
            return False
        entry.checked = True
        self._persist(path, entry, cutoff)
        try:
            response = self.client.request(
                "GET",
                self._url(entry),
                headers={
                    "X-Worker-Id": self._worker_id,
                    "X-Attempt-Id": entry.attempt_id,
                    "X-Checkpoint-Digest": entry.digest,
                },
            )
        except (ValueError, httpx.InvalidURL):
            entry.state = "route_invalid"
            self._persist(path, entry, cutoff)
        except httpx.HTTPError as error:
            if isinstance(error, httpx.HTTPStatusError):
                entry.status = error.response.status_code
                if entry.status == 409 and _is_conflict(error):
                    entry.state = "conflict"
                self._persist(path, entry, cutoff)
        else:
            if entry.matches_receipt(response, query=True):
                path.unlink()
                self._log(entry, "receipt_confirmed")
                return True
        return False

    def recover(self, *, stopped: Callable[[], bool]) -> None:
        for path in sorted(self.directory.glob("*.json")):
            if stopped():
                return
            try:
                with self._entry_lock(path) as acquired:
                    if not acquired:
                        continue
                    try:
                        stored = self._restore(path)
                    except (ValueError, TypeError, RecursionError):
                        path.replace(path.with_suffix(".rejected"))
                        LOGGER.warning("checkpoint recovery found an invalid entry")
                        continue
                    if stored is not None:
                        entry, cutoff = stored
                        self.deliver(path, entry, cutoff, stopped=stopped)
            except FileNotFoundError:
                continue
            except Exception as error:
                LOGGER.warning("checkpoint recovery failed: error_type=%s", type(error).__name__)

    @staticmethod
    def _url(entry: CheckpointEntry) -> str:
        return task_path(CHECKPOINT_PATH.replace("{stage}", entry.stage), entry.task_id)

    def _log(self, entry: CheckpointEntry, outcome: str) -> None:
        log = LOGGER.info if outcome in {"delivered", "receipt_confirmed"} else LOGGER.warning
        log(
            "checkpoint %s: worker_id=%s task_id=%s attempt_id=%s stage=%s sends=%d "
            "receipt_checked=%s status=%s age_seconds=%.1f",
            outcome,
            self._worker_id,
            entry.task_id,
            entry.attempt_id,
            entry.stage,
            entry.sends,
            entry.checked,
            entry.status,
            (datetime.now(UTC) - entry.started_at).total_seconds(),
        )


def _is_conflict(error: httpx.HTTPError) -> bool:
    if isinstance(error, httpx.HTTPStatusError):
        try:
            return read_object(error.response.content).get("code") == CONFLICT_CODE
        except (ValueError, RecursionError, httpx.ResponseNotRead):
            pass
    return False


def _retry_delay(error: httpx.HTTPError, sends: int) -> float:
    delay = 0.5 * sends
    if not isinstance(error, httpx.HTTPStatusError) or error.response.status_code != 429:
        return delay
    value = error.response.headers.get("Retry-After", "")
    try:
        if value.isascii() and value.isdecimal():
            retry_after = float(value)
        else:
            retry_after = (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()
        return max(delay, retry_after) if math.isfinite(retry_after) else delay
    except (ValueError, TypeError, OverflowError):
        return delay
