from __future__ import annotations

import asyncio
import json
import signal
import threading
from contextlib import suppress
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from test_worker import __main__ as worker_main
from test_worker.contracts.types import (
    UiCaseRunSnapshot,
    UiCaseSnapshot,
    UiWorkerTask,
    UiWorkerTaskSnapshotResponse,
    WorkerConfig,
)
from test_worker.control_plane import client as control_plane
from test_worker.control_plane.client import (
    ClaimedTask,
    ControlPlaneClient,
    ControlPlaneRequestError,
    ExecutionLeaseLost,
)
from test_worker.poller import task_poller
from test_worker.poller.task_poller import TaskLease, TaskPoller


def test_shutdown_signal_cancels_worker_and_runs_cleanup(monkeypatch) -> None:
    registered_handlers: dict[signal.Signals, tuple] = {}
    cleanup_completed = asyncio.Event()
    worker_started = asyncio.Event()

    async def fake_main() -> None:
        worker_started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleanup_completed.set()

    async def run_scenario() -> None:
        loop = asyncio.get_running_loop()

        def capture_handler(handled_signal, callback, *args) -> None:
            registered_handlers[handled_signal] = (callback, args)

        monkeypatch.setattr(loop, "add_signal_handler", capture_handler)
        monkeypatch.setattr(loop, "remove_signal_handler", lambda handled_signal: True)
        monkeypatch.setattr(worker_main, "_main", fake_main)

        shutdown_task = asyncio.create_task(worker_main._run_with_shutdown_signals())
        await worker_started.wait()

        callback, args = registered_handlers[signal.SIGTERM]
        callback(*args)
        await shutdown_task

    asyncio.run(run_scenario())

    assert cleanup_completed.is_set()


def test_canceling_claimed_task_reports_shutdown_canceled() -> None:
    class FakeControlPlaneClient:
        def __init__(self) -> None:
            self.completed = []

        def report_task_started(self, task_id, payload) -> None:
            return None

        async def get_task_snapshot(
            self, task_id, *_args
        ) -> UiWorkerTaskSnapshotResponse:
            return UiWorkerTaskSnapshotResponse(
                task_type="case_debug",
                case_run=UiCaseRunSnapshot(
                    task_id=task_id,
                    run_id="run-1",
                    case=UiCaseSnapshot(case_id="case-1"),
                ),
            )

        def report_task_completed(self, task_id, result) -> None:
            self.completed.append((task_id, result))

    class BlockingCaseRunner:
        def __init__(self) -> None:
            self.started = asyncio.Event()
            self.cleaned_up = asyncio.Event()

        async def run(self, snapshot):
            self.started.set()
            try:
                await asyncio.Event().wait()
            finally:
                self.cleaned_up.set()

    async def run_scenario() -> tuple[FakeControlPlaneClient, BlockingCaseRunner]:
        config = WorkerConfig(
            mode="poll",
            worker_id="worker-1",
            control_plane_base_url="http://control-plane",
            worker_token="token",
            poll_interval_ms=100,
            request_timeout_ms=1000,
            heartbeat_interval_ms=1000,
            artifacts_root_dir="artifacts",
            trace_enabled=False,
            snapshot_file="",
        )
        client = FakeControlPlaneClient()
        runner = BlockingCaseRunner()
        poller = TaskPoller(config, client, runner, object())  # type: ignore[arg-type]
        claimed_task = UiWorkerTask(
            task_id="task-1",
            task_type="case_debug",
            run_id="run-1",
            case_id="case-1",
        )

        execution = asyncio.create_task(
            poller._handle_task(
                claimed_task,
                {
                    "X-Worker-Id": "worker-1",
                    "X-Run-Id": "run-1",
                    "X-Worker-Lease-Proof": "fixture-proof",
                },
            )
        )
        await runner.started.wait()
        execution.cancel()
        with pytest.raises(asyncio.CancelledError):
            await execution
        return client, runner

    client, runner = asyncio.run(run_scenario())

    assert runner.cleaned_up.is_set()
    assert len(client.completed) == 1
    _, result = client.completed[0]
    assert result.status == "canceled"
    assert result.error_message == "worker shutting down"


def test_heartbeat_rejection_releases_a_task_waiting_for_its_snapshot():
    read_started = threading.Event()
    read_closed = asyncio.Event()
    runner = SimpleNamespace(run=AsyncMock())

    class Client:
        def report_task_started(self, *args):
            pass

        async def get_task_snapshot(self, *args):
            read_started.set()
            try:
                await asyncio.Event().wait()
            finally:
                read_closed.set()

        def report_task_heartbeat(self, *args):
            assert read_started.wait(timeout=1)
            raise ControlPlaneRequestError("POST", "/heartbeat", 409)

        report_task_completed = AsyncMock()

    async def execute():
        client = Client()
        poller = TaskPoller(
            SimpleNamespace(worker_id="worker", heartbeat_interval_ms=1),
            client,
            runner,
            runner,
        )
        await asyncio.wait_for(
            poller._handle_task(UiWorkerTask("task", "case_debug", "run")),
            timeout=1,
        )
        assert read_closed.is_set()
        client.report_task_completed.assert_not_called()
        runner.run.assert_not_called()

    asyncio.run(execute())


@pytest.mark.parametrize(
    "task_type,snapshot_key,runner_name",
    [
        ("case_debug", "caseRun", "UiCaseRunner"),
        ("suite_run", "suiteRun", "UiSuiteRunner"),
        ("api_case_debug", "caseRun", "ApiCaseRunner"),
        ("api_collection_run", "collectionRun", "ApiCollectionRunner"),
    ],
)
@pytest.mark.parametrize("wrapped", [True, False])
def test_once_executes_a_local_snapshot_without_a_platform_claim(
    monkeypatch, tmp_path, task_type, snapshot_key, runner_name, wrapped
):
    path = tmp_path / "snapshot.json"
    payload = {"runId": "local-run"}
    if task_type == "api_case_debug":
        payload.update(caseId="case", request={})
    elif task_type == "api_collection_run":
        payload.update(collectionRunId="collection", items=[])
    elif task_type == "suite_run":
        payload.update(items=[])
    else:
        payload.update(case={"caseId": "case"})
    content = {"taskType": task_type, snapshot_key: payload} if wrapped else payload
    path.write_text(json.dumps(content), encoding="utf-8")
    monkeypatch.setattr(
        worker_main,
        "load_config",
        lambda: SimpleNamespace(mode="once", snapshot_file=str(path)),
    )
    monkeypatch.setattr(worker_main, "UiCaseRunner", lambda *_args: None)
    monkeypatch.setattr(worker_main, "UiSuiteRunner", lambda *_args: None)
    forbidden = AsyncMock(side_effect=AssertionError("offline mode cannot poll"))
    monkeypatch.setattr(worker_main, "_run_poll", forbidden)
    result = (
        {"status": "success", "success": True}
        if task_type.startswith("api_")
        else SimpleNamespace(task_id="", status="success", success=True)
    )
    runner = SimpleNamespace(run=AsyncMock(return_value=result))
    monkeypatch.setattr(worker_main, runner_name, lambda *_args: runner)

    asyncio.run(worker_main._main())

    forbidden.assert_not_called()
    runner.run.assert_awaited_once()
    snapshot = runner.run.call_args.args[0]
    assert (
        snapshot.get("runId") if isinstance(snapshot, dict) else snapshot.run_id
    ) == "local-run"


def test_control_plane_disconnect_stops_operation_after_lease_window() -> None:
    class DisconnectedClient:
        def report_task_heartbeat(self, *args):
            raise ConnectionError("control plane unreachable")

        def task_stop_requested(self, *args):
            return False

    async def run() -> tuple[list[str], TaskLease]:
        poller = TaskPoller(
            SimpleConfig(heartbeat_interval_ms=1),
            DisconnectedClient(),
            None,
            None,
        )
        lease = TaskLease(0.1)
        effects: list[str] = []

        async def operation():
            try:
                await asyncio.sleep(0.5)
                effects.append("side-effect")
            finally:
                effects.append("canceled")

        heartbeat = asyncio.create_task(poller._heartbeat_loop("ui", "task-1", lease))
        try:
            with pytest.raises(ExecutionLeaseLost):
                await asyncio.wait_for(
                    poller._run_until_stopped("api", "task-1", operation, lease=lease),
                    timeout=1,
                )
        finally:
            heartbeat.cancel()
            with suppress(asyncio.CancelledError):
                await heartbeat
        return effects, lease

    effects, lease = asyncio.run(run())

    assert effects == ["canceled"]
    assert lease.lost


def test_heartbeat_rejection_expires_local_lease() -> None:
    class RejectedClient:
        def report_task_heartbeat(self, *args):
            raise ControlPlaneRequestError("POST", "/heartbeat", 403)

    async def run() -> TaskLease:
        lease = TaskLease(5)
        poller = TaskPoller(
            SimpleConfig(heartbeat_interval_ms=1),
            RejectedClient(),
            None,
            None,
        )
        await asyncio.wait_for(poller._heartbeat_loop("ui", "task-1", lease), timeout=1)
        return lease

    lease = asyncio.run(run())

    assert lease.lost


class SimpleConfig:
    def __init__(self, *, heartbeat_interval_ms: int) -> None:
        self.worker_id = "worker-1"
        self.heartbeat_interval_ms = heartbeat_interval_ms


@pytest.mark.parametrize("cause", ["heartbeat", "deadline", "shutdown"])
def test_runner_rechecks_authority_when_it_gets_scheduled(monkeypatch, cause):
    async def execute():
        now = 0.0
        lease = TaskLease(10, clock=lambda: now)
        owner = asyncio.current_task()
        loop = asyncio.get_running_loop()
        effects = []
        heartbeating = asyncio.Event()
        response = loop.create_future()

        def heartbeat_request(*_args):
            raise AssertionError("the test must control when the heartbeat responds")

        to_thread = asyncio.to_thread

        async def send(call, *args):
            if call is heartbeat_request:
                heartbeating.set()
                return await response
            return await to_thread(call, *args)

        def revoke():
            nonlocal now
            if cause == "deadline":
                now = 10.0
            else:
                owner.cancel()

        async def operation():
            effects.append("started")

        client = SimpleNamespace(
            task_stop_requested=lambda *_args: False,
            report_api_task_heartbeat=heartbeat_request,
        )
        poller = TaskPoller(SimpleConfig(heartbeat_interval_ms=1), client, None, None)
        if cause == "heartbeat":
            monkeypatch.setattr(asyncio, "to_thread", send)
            heartbeat = asyncio.create_task(
                poller._heartbeat_loop("api", "task", lease)
            )
            await asyncio.wait_for(heartbeating.wait(), 1)
            # Queue the actual 409 response ahead of the runner, after snapshot handoff.
            response.set_exception(ControlPlaneRequestError("POST", "/heartbeat", 409))
        else:
            loop.call_soon(revoke)
        expected = asyncio.CancelledError if cause == "shutdown" else ExecutionLeaseLost
        with pytest.raises(expected):
            await poller._run_until_stopped("api", "task", operation, lease)
        if cause == "heartbeat":
            await heartbeat
            assert lease.lost
        assert effects == []

    asyncio.run(execute())


@pytest.mark.parametrize("domain", ["api", "ui"])
@pytest.mark.parametrize("cause", ["heartbeat", "deadline", "queued"])
def test_shutdown_without_a_live_lease_does_not_report_canceled(
    monkeypatch, domain, cause
):
    async def execute():
        now = 0.0
        lease = TaskLease(30, clock=lambda: now)
        monkeypatch.setattr(task_poller, "TaskLease", lambda *_args: lease)
        loaded = asyncio.Event()
        queued = asyncio.Event()
        send_report = asyncio.Event()
        deliver = task_poller.deliver

        async def wait_before_dispatch(task_id, callback):
            queued.set()
            await send_report.wait()
            await deliver(task_id, callback)

        async def read(*_args):
            loaded.set()
            await asyncio.Event().wait()

        completion = []
        client = SimpleNamespace(
            report_task_started=lambda *_args: None,
            report_api_task_started=lambda *_args: None,
            get_task_snapshot=read,
            get_api_task_snapshot=read,
            report_task_completed=lambda _id, result: completion.append(result),
            report_api_task_completed=lambda _id, result: completion.append(result),
        )
        poller = TaskPoller(
            SimpleConfig(heartbeat_interval_ms=10000), client, None, None
        )
        execution = (
            poller._handle_task(UiWorkerTask("task", "case_debug", "run"))
            if domain == "ui"
            else poller._handle_api_task(
                {"taskId": "task", "taskType": "api_case_debug"}
            )
        )
        task = asyncio.create_task(execution)
        await asyncio.wait_for(loaded.wait(), 1)
        if cause == "heartbeat":
            lease.expire()
        elif cause == "deadline":
            now = 30.0
        else:
            monkeypatch.setattr(task_poller, "deliver", wait_before_dispatch)
        task.cancel()
        if cause == "queued":
            await asyncio.wait_for(queued.wait(), 1)
            lease.expire()
            send_report.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 1)
        assert completion == []

    asyncio.run(execute())


@pytest.mark.parametrize("cause", ["deadline", "shutdown", "heartbeat"])
def test_snapshot_closes_the_trickling_connection(tmp_path, cause):
    async def execute():
        received = asyncio.Event()
        disconnected = asyncio.Event()
        server_finished = asyncio.Event()
        release = asyncio.Event()

        async def serve(reader, writer):
            try:
                await reader.readuntil(b"\r\n\r\n")
                received.set()
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 10000\r\n\r\n")
                async with asyncio.TaskGroup() as group:
                    waiting_for_close = group.create_task(reader.read())
                    while not release.is_set() and not waiting_for_close.done():
                        writer.write(b" ")
                        await writer.drain()
                        await asyncio.sleep(0.02)
                    if waiting_for_close.done():
                        disconnected.set()
                    else:
                        waiting_for_close.cancel()
            finally:
                writer.close()
                await writer.wait_closed()
                server_finished.set()

        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        config = WorkerConfig(
            "poll",
            "worker",
            f"http://127.0.0.1:{port}",
            "fixture-token",
            1,
            1000,
            10000,
            str(tmp_path),
            False,
            "",
        )
        client = ControlPlaneClient(config)
        loop = asyncio.get_running_loop()
        rejected = asyncio.Event()
        heartbeat = asyncio.create_task(rejected.wait())
        deadline = loop.time() + (0.4 if cause == "deadline" else 30)
        loading = asyncio.create_task(
            task_poller._read_snapshot(
                client.get_api_task_snapshot,
                "task",
                {},
                lambda: deadline - loop.time(),
                heartbeat,
                TaskLease(30),
            )
        )
        try:
            await asyncio.wait_for(received.wait(), 1)
            if cause == "shutdown":
                loading.cancel()
            elif cause == "heartbeat":
                rejected.set()
            expected = (
                asyncio.CancelledError if cause == "shutdown" else ExecutionLeaseLost
            )
            with pytest.raises(expected):
                await asyncio.wait_for(loading, 1)
            await asyncio.wait_for(disconnected.wait(), 0.5)
        finally:
            release.set()
            loading.cancel()
            heartbeat.cancel()
            server.close()
            await server.wait_closed()
            if received.is_set():
                await asyncio.wait_for(server_finished.wait(), 1)
            await asyncio.gather(heartbeat, loading, return_exceptions=True)
            client._client.close()

    asyncio.run(execute())


def test_shutdown_during_snapshot_backoff_prevents_another_get(monkeypatch, tmp_path):
    async def execute():
        loop = asyncio.get_running_loop()
        backing_off = asyncio.Event()
        release_retry = asyncio.Event()
        backoff_closed = asyncio.Event()
        delivering = asyncio.Event()
        finish_delivery = threading.Event()
        snapshots = []

        async def backoff(_seconds):
            backing_off.set()
            try:
                await release_retry.wait()
            finally:
                backoff_closed.set()

        def response(request):
            snapshots.append(request.headers.get("X-Worker-Lease-Proof") is not None)
            return httpx.Response(503)

        def complete(_task_id, result):
            assert result["status"] == "canceled"
            loop.call_soon_threadsafe(delivering.set)
            finish_delivery.wait(timeout=2)

        monkeypatch.setattr(control_plane, "sleep", backoff)
        config = WorkerConfig(
            "poll",
            "worker",
            "http://control-plane",
            "fixture-token",
            1,
            1000,
            10000,
            str(tmp_path),
            False,
            "",
        )
        client = ControlPlaneClient(config)
        monkeypatch.setattr(client, "report_api_task_started", lambda *_args: None)
        monkeypatch.setattr(client, "report_api_task_completed", complete)
        poller = TaskPoller(config, client, None, None)
        http = httpx.AsyncClient(
            base_url=config.control_plane_base_url,
            transport=httpx.MockTransport(response),
        )
        monkeypatch.setattr(client, "_snapshot_client", lambda: http)

        async def main():
            await poller._handle_api_task(
                {"taskId": "task", "taskType": "api_case_debug"},
                {"X-Worker-Lease-Proof": "fixture-proof"},
            )

        handlers = {}
        monkeypatch.setattr(
            loop,
            "add_signal_handler",
            lambda signum, cb, *args: handlers.update({signum: (cb, args)}),
        )
        monkeypatch.setattr(loop, "remove_signal_handler", lambda _signum: True)
        monkeypatch.setattr(worker_main, "_main", main)
        task = asyncio.create_task(worker_main._run_with_shutdown_signals())
        try:
            await asyncio.wait_for(backing_off.wait(), 1)
            release_retry.set()
            callback, args = handlers[signal.SIGTERM]
            callback(*args)
            await asyncio.wait_for(delivering.wait(), 1)
            assert backoff_closed.is_set()
            assert http.is_closed
            assert snapshots == [True]
        finally:
            release_retry.set()
            finish_delivery.set()
            await asyncio.wait_for(task, 1)
            client._client.close()
        assert snapshots == [True]

    asyncio.run(execute())


@pytest.mark.parametrize("body", ["truncated", "stalled"])
def test_snapshot_conflict_drops_the_task_before_reading_the_body(
    monkeypatch, tmp_path, body
):
    async def execute():
        requests = []
        connection_closed = asyncio.Event()

        async def serve(reader, writer):
            try:
                request = await reader.readuntil(b"\r\n\r\n")
                requests.append(b"x-worker-lease-proof:" in request.lower())
                writer.write(b"HTTP/1.1 409 Conflict\r\nContent-Length: 10000\r\n\r\n{")
                await writer.drain()
                if body == "stalled":
                    assert await asyncio.wait_for(reader.read(), 2) == b""
            finally:
                writer.close()
                await writer.wait_closed()
                connection_closed.set()

        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        config = WorkerConfig(
            "poll",
            "worker",
            f"http://127.0.0.1:{port}",
            "fixture-token",
            1,
            120,
            10000,
            str(tmp_path),
            False,
            "",
        )
        client = ControlPlaneClient(config)
        snapshot_http = client._snapshot_client()
        completion = []
        runner = SimpleNamespace(run=AsyncMock())
        poller = TaskPoller(config, client, None, None)
        poller._api_case_runner = runner
        monkeypatch.setattr(client, "_snapshot_client", lambda: snapshot_http)
        monkeypatch.setattr(client, "report_api_task_started", lambda *_args: None)
        monkeypatch.setattr(
            client,
            "report_api_task_completed",
            lambda _id, result: completion.append(result["status"]),
        )
        try:
            await asyncio.wait_for(
                poller._handle_api_task(
                    {"taskId": "task", "taskType": "api_case_debug"},
                    {"X-Worker-Lease-Proof": "fixture-proof"},
                ),
                2,
            )
            await asyncio.wait_for(connection_closed.wait(), 1)
        finally:
            server.close()
            await server.wait_closed()
            client._client.close()

        assert (requests, completion, snapshot_http.is_closed) == ([True], [], True)
        runner.run.assert_not_called()

    asyncio.run(execute())


def test_shutdown_after_observed_snapshot_conflict_drops_only_the_rejected_task():
    async def execute():
        waiting_for_snapshot = asyncio.Event()
        conflict = asyncio.Event()
        waiting_for_shutdown = asyncio.Event()
        completed = []

        async def read(task_id, *_args):
            if task_id == "rejected":
                waiting_for_snapshot.set()
                await conflict.wait()
                # Cancel the owner after this coroutine has classified the 409.
                asyncio.get_running_loop().call_soon(rejected.cancel)
                raise ControlPlaneRequestError("GET", "/snapshot", 409)
            if task_id == "shutdown":
                waiting_for_shutdown.set()
                await asyncio.Event().wait()
            return {"caseRun": {"runId": task_id}}

        client = SimpleNamespace(
            report_api_task_started=lambda *_args: None,
            get_api_task_snapshot=read,
            task_stop_requested=lambda *_args: False,
            report_api_task_completed=lambda task_id, result: completed.append(
                (task_id, result["status"])
            ),
        )
        runner = SimpleNamespace(run=AsyncMock(return_value={"status": "success"}))
        poller = TaskPoller(
            SimpleConfig(heartbeat_interval_ms=10000), client, None, None
        )
        poller._api_case_runner = runner

        def claim(task_id):
            return poller._run_claimed(
                "api",
                ClaimedTask({"taskId": task_id, "taskType": "api_case_debug"}, {}),
            )

        rejected = asyncio.create_task(claim("rejected"))
        await asyncio.wait_for(waiting_for_snapshot.wait(), 1)
        conflict.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(rejected, 1)
        assert completed == []
        runner.run.assert_not_called()
        assert not poller._busy.is_set()

        await asyncio.wait_for(claim("next"), 1)
        shutdown = asyncio.create_task(claim("shutdown"))
        await asyncio.wait_for(waiting_for_shutdown.wait(), 1)
        shutdown.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(shutdown, 1)
        assert completed == [("next", "success"), ("shutdown", "canceled")]
        runner.run.assert_awaited_once_with({"runId": "next"})
        assert not poller._busy.is_set()

    asyncio.run(execute())


@pytest.mark.parametrize("status,expected", [(409, []), (422, ["canceled"])])
def test_sigterm_while_snapshot_stream_closes_preserves_the_header_decision(
    monkeypatch, tmp_path, status, expected
):
    async def execute():
        closing = asyncio.Event()
        released = asyncio.Event()
        completed = []

        class RefusedBody(httpx.AsyncByteStream):
            async def __aiter__(self):
                pytest.fail("a rejected snapshot body must not be read")
                yield b""

            async def aclose(self):
                closing.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    released.set()

        config = WorkerConfig(
            "poll",
            "worker",
            "http://control-plane",
            "fixture-token",
            1,
            1000,
            10000,
            str(tmp_path),
            False,
            "",
        )
        client = ControlPlaneClient(config)
        http = httpx.AsyncClient(
            base_url=config.control_plane_base_url,
            transport=httpx.MockTransport(
                lambda _request: httpx.Response(status, stream=RefusedBody())
            ),
        )
        monkeypatch.setattr(client, "_snapshot_client", lambda: http)
        monkeypatch.setattr(client, "report_api_task_started", lambda *_args: None)
        monkeypatch.setattr(
            client,
            "report_api_task_completed",
            lambda _id, result: completed.append(result["status"]),
        )
        runner = SimpleNamespace(run=AsyncMock())
        poller = TaskPoller(config, client, None, None)
        poller._api_case_runner = runner

        async def main():
            await poller._handle_api_task(
                {"taskId": "task", "taskType": "api_case_debug"}
            )

        handlers = {}
        loop = asyncio.get_running_loop()
        monkeypatch.setattr(
            loop,
            "add_signal_handler",
            lambda signum, callback, *args: handlers.update({signum: (callback, args)}),
        )
        monkeypatch.setattr(loop, "remove_signal_handler", lambda _signum: True)
        monkeypatch.setattr(worker_main, "_main", main)
        worker = asyncio.create_task(worker_main._run_with_shutdown_signals())
        try:
            await asyncio.wait_for(closing.wait(), 1)
            callback, args = handlers[signal.SIGTERM]
            callback(*args)
            await asyncio.wait_for(worker, 1)
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
            client._client.close()
        assert released.is_set() and http.is_closed
        assert completed == expected
        runner.run.assert_not_called()

    asyncio.run(execute())


@pytest.mark.parametrize("arrival", [13.0, 14.0])
def test_renewal_does_not_extend_lease_by_response_latency(arrival):
    now = 0.0
    lease = TaskLease(10, clock=lambda: now)
    now = 3.0
    started = lease.request_started()
    now = 9.0
    lease.renew(started)
    assert lease.remaining_seconds() == 4
    now = arrival
    lease.renew(12.0)
    assert lease.lost


@pytest.mark.parametrize("domain", ["api", "ui"])
def test_short_lease_clamps_heartbeat(monkeypatch, domain):
    lease = TaskLease(1)
    poller = TaskPoller(SimpleConfig(heartbeat_interval_ms=10000), None, None, None)

    async def observe(delay):
        assert 0 < delay <= 1 / 3
        lease.finishing = True

    monkeypatch.setattr(asyncio, "sleep", observe)
    asyncio.run(poller._heartbeat_loop(domain, "task", lease))
    assert lease.finishing


@pytest.mark.parametrize("domain", ["api", "ui"])
@pytest.mark.parametrize("failed", [True, False])
def test_user_stop_wins_when_operation_finishes_in_same_turn(
    monkeypatch, domain, failed
):
    poller = TaskPoller(SimpleConfig(heartbeat_interval_ms=10000), None, None, None)
    monkeypatch.setattr(poller, "_wait_for_stop", AsyncMock(return_value=None))
    operation = AsyncMock(
        return_value="completed", side_effect=RuntimeError if failed else None
    )
    with pytest.raises(task_poller.UserStopped):
        asyncio.run(poller._run_until_stopped(domain, "task", operation))
    operation.assert_awaited_once()
