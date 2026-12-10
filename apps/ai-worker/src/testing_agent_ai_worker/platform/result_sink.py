"""Platform lifecycle callback sink.

调用链路：
- `WorkerRunner -> HttpResultSink`
- `HttpResultSink -> started/heartbeat/progress/completed`

这里统一维护 worker 内部结果模型到平台接口字段的映射关系。
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from testing_agent_ai_worker.models.execution import TaskProgress, TaskResult
from testing_agent_ai_worker.platform.http_client import PlatformHttpClient
from testing_agent_ai_worker.platform.protocol_json import read_object
from testing_agent_ai_worker.platform.task_paths import task_path


@dataclass(frozen=True)
class HeartbeatAck:
    renewed: bool
    terminal: bool
    lease_expires_at: datetime | None

    @classmethod
    def parse(cls, data: bytes, *, task_id: str, worker_id: str) -> HeartbeatAck:
        body = read_object(data)
        if body.get("taskId") != task_id or body.get("workerId") != worker_id:
            raise ValueError("Heartbeat ACK identity mismatch")
        renewed, terminal, expiry = (
            body.get("renewed"),
            body.get("terminal"),
            body["leaseExpiresAt"],
        )
        if renewed is False and terminal is True and expiry is None:
            return cls(False, True, None)
        if (
            renewed is True
            and terminal is False
            and isinstance(expiry, str)
            and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)", expiry)
        ):
            return cls(True, False, datetime.fromisoformat(expiry).astimezone(UTC))
        raise ValueError("Invalid heartbeat ACK state")


class ResultSink(Protocol):
    """Lifecycle events for one attempt.

    ``deadline_monotonic`` bounds a call that renews the lease, so a hanging request cannot
    outlast the lease it was meant to extend. A completion retry's ``start_before_monotonic``
    limits admission only. Once sent, the request uses the configured timeout.
    """

    def mark_started(
        self,
        task_id: str,
        attempt_id: str,
        started_at_iso: str,
        *,
        deadline_monotonic: float | None = None,
    ) -> None: ...
    def send_heartbeat(
        self,
        task_id: str,
        attempt_id: str,
        heartbeat_at_iso: str,
        *,
        deadline_monotonic: float | None = None,
        ack_v1: bool = False,
    ) -> HeartbeatAck | None: ...
    def submit_progress(
        self,
        progress: TaskProgress,
        *,
        deadline_monotonic: float | None = None,
        stopped: Callable[[], bool] | None = None,
    ) -> None: ...
    def submit_result(
        self,
        result: TaskResult,
        *,
        start_before_monotonic: float | None = None,
        stopped: Callable[[], bool] | None = None,
    ) -> None: ...


class HttpResultSink:
    """把内部生命周期事件写回平台接口。"""

    def __init__(
        self,
        *,
        client: PlatformHttpClient,
        worker_id: str,
        started_path_template: str,
        heartbeat_path_template: str,
        progress_path_template: str,
        completed_path_template: str,
    ) -> None:
        self.client = client
        self.worker_id = worker_id
        self.started_path_template = started_path_template
        self.heartbeat_path_template = heartbeat_path_template
        self.progress_path_template = progress_path_template
        self.completed_path_template = completed_path_template

    def mark_started(
        self,
        task_id: str,
        attempt_id: str,
        started_at_iso: str,
        *,
        deadline_monotonic: float | None = None,
    ) -> None:
        """回传 started。"""

        self.client.post(
            task_path(self.started_path_template, task_id),
            json_body={
                "workerId": self.worker_id,
                "attemptId": attempt_id,
                "startedAt": started_at_iso,
            },
            deadline_monotonic=deadline_monotonic,
        )

    def send_heartbeat(
        self,
        task_id: str,
        attempt_id: str,
        heartbeat_at_iso: str,
        *,
        deadline_monotonic: float | None = None,
        ack_v1: bool = False,
    ) -> HeartbeatAck | None:
        """回传 heartbeat。"""

        path = task_path(self.heartbeat_path_template, task_id)
        body = {
            "workerId": self.worker_id,
            "attemptId": attempt_id,
            "heartbeatAt": heartbeat_at_iso,
        }
        if not ack_v1:
            payload = self.client.post(path, json_body=body, deadline_monotonic=deadline_monotonic)
            if payload and any(
                field in payload for field in ("renewed", "terminal", "leaseExpiresAt")
            ):
                raise ValueError("Unexpected heartbeat ACK for an unnegotiated claim")
            return None
        response = self.client.request(
            "POST",
            path,
            body=body,
            headers={"X-AI-Heartbeat-Ack": "1"},
            deadline_monotonic=deadline_monotonic,
        )
        if response.status_code != 200:
            raise ValueError("Expected heartbeat ACK")
        return HeartbeatAck.parse(response.content, task_id=task_id, worker_id=self.worker_id)

    def submit_progress(
        self,
        progress: TaskProgress,
        *,
        deadline_monotonic: float | None = None,
        stopped: Callable[[], bool] | None = None,
    ) -> None:
        """回传 progress。

        平台沿用 `configJson/resultYaml/resultSummaryJson` 三个通用字段承载中间结果。
        """

        if progress.local_only:
            return
        self.client.patch(
            task_path(self.progress_path_template, progress.task_id),
            json_body={
                "workerId": self.worker_id,
                "taskId": progress.task_id,
                "attemptId": progress.attempt_id,
                "currentStage": progress.current_stage,
                "stageStatus": progress.stage_status,
                "configJson": progress.intermediate_json_text,
                "resultSummaryJson": progress.result_summary_json,
            },
            deadline_monotonic=deadline_monotonic,
            stopped=stopped,
        )

    def submit_result(
        self,
        result: TaskResult,
        *,
        start_before_monotonic: float | None = None,
        stopped: Callable[[], bool] | None = None,
    ) -> None:
        """回传 completed。"""

        self.client.post(
            task_path(self.completed_path_template, result.task_id),
            json_body={
                "workerId": self.worker_id,
                "taskId": result.task_id,
                "attemptId": result.attempt_id,
                "status": result.status.value,
                "startedAt": result.started_at.isoformat(),
                "finishedAt": result.finished_at.isoformat(),
                "errorMessage": result.error_message or "",
                "configJson": result.intermediate_json_text,
                "resultYaml": result.output_yaml,
                "resultSummaryJson": result.result_summary_json,
            },
            start_before_monotonic=start_before_monotonic,
            stopped=stopped,
        )
