"""Task-scoped lease loss through real Pi pipes and the pinned Nanobot SDK."""

import asyncio
import json
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

import httpx

from testing_agent_ai_worker.agent import create_agent
from testing_agent_ai_worker.agent.cancellation import TaskCancellation, run_task_async
from testing_agent_ai_worker.config.models import PiConfig
from testing_agent_ai_worker.core.children import children
from testing_agent_ai_worker.models.execution import TaskResult, TaskStatus
from testing_agent_ai_worker.models.task import Task, TaskPayload
from testing_agent_ai_worker.platform.result_sink import HeartbeatAck
from testing_agent_ai_worker.worker.lifecycle import WorkerLifecycle
from testing_agent_ai_worker.worker.runner import WorkerRunner


def task(task_id):
    return Task(
        task_id=task_id,
        attempt_id=f"{task_id}-attempt",
        task_type="fixture",
        lease_seconds=20,
        payload=TaskPayload(),
        heartbeat_ack_v1=True,
    )


class TerminalSink:
    def __init__(self):
        self.terminal = threading.Event()
        self.completed = []

    def mark_started(self, *_args, **_kwargs):
        pass

    def send_heartbeat(self, task_id, _attempt_id, _clock, *, ack_v1, deadline_monotonic):
        assert ack_v1
        if task_id == "stop" and self.terminal.is_set():
            return HeartbeatAck(False, True, None)
        return HeartbeatAck(True, False, datetime.now(UTC))

    def submit_result(self, result, **_kwargs):
        self.completed.append(result)


class ModelExecutor:
    def __init__(self, dispatch):
        self.dispatch = dispatch

    def execute(self, task, started_at, _progress):
        output = run_task_async(self.dispatch(task.task_id))
        return TaskResult(
            task_id=task.task_id,
            attempt_id=task.attempt_id,
            status=TaskStatus.SUCCESS,
            output_yaml=output,
            started_at=started_at,
            finished_at=datetime.now(UTC),
        )


def worker(dispatch):
    sink = TerminalSink()
    runner = WorkerRunner(
        executor=ModelExecutor(dispatch),
        result_sink=sink,
        lifecycle=WorkerLifecycle(
            heartbeat_interval_seconds=0.04,
            poll_interval_seconds=1,
            run_once=False,
        ),
    )
    return runner, sink


def await_file(path):
    cutoff = time.monotonic() + 5
    while time.monotonic() < cutoff:
        if path.exists() and path.stat().st_size:
            return path.read_text()
        time.sleep(0.02)
    raise AssertionError(f"Fixture did not initialize: {path.name}")


def live_process(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False


class TaskLeaseCancellationTests(unittest.TestCase):
    def test_pi_does_not_spawn_when_terminal_ack_arrives_during_media_preparation(self):
        entered = threading.Event()
        release = threading.Event()
        lost = threading.Event()
        real_read = Path.read_bytes
        real_cancel = TaskCancellation.cancel

        def read(path):
            if path == image:
                entered.set()
                if not release.wait(5):
                    raise AssertionError("media preparation barrier timed out")
            return real_read(path)

        def cancel(scope):
            changed = real_cancel(scope)
            if changed:
                lost.set()
            return changed

        with TemporaryDirectory() as directory:
            root = Path(directory)
            image = root / "fixture.png"
            image.write_bytes(b"fixture")
            config = root / "pi.json"
            config.write_text(
                json.dumps(
                    {
                        **PiConfig(runtime_root=directory).model_dump(),
                        "api_key": "fixture-key",
                        "base_url": "https://model.invalid/v1",
                        "model": "fixture-model",
                    }
                )
            )

            async def dispatch(task_id):
                async with create_agent(
                    config_path=str(config), workspace=str(root / task_id), backend="pi"
                ) as bot:
                    return (
                        await bot.run_with_subagents(
                            "fixture",
                            session_key=task_id,
                            media=[str(image)],
                        )
                    ).content

            runner, sink = worker(dispatch)
            spawn = AsyncMock(side_effect=AssertionError("expired Pi invocation tried to spawn"))
            with (
                patch.object(Path, "read_bytes", read),
                patch.object(TaskCancellation, "cancel", cancel),
                patch.object(asyncio, "create_subprocess_exec", spawn),
                ThreadPoolExecutor() as pool,
            ):
                future = pool.submit(runner.process_task, task("stop"))
                try:
                    self.assertTrue(entered.wait(2))
                    sink.terminal.set()
                    self.assertTrue(lost.wait(2))
                finally:
                    release.set()
                self.assertIsNone(future.result(2))
            spawn.assert_not_awaited()
            self.assertFalse(list(root.glob("pi-agent-*")))
            self.assertEqual(sink.completed, [])

    @unittest.skipUnless(Path("/proc/self").is_dir(), "requires Linux process groups")
    def test_terminal_ack_kills_only_the_active_pi_rpc_process_group(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            exe = root / "pi-peer"
            exe.write_text(
                f"#!{sys.executable}\n"
                + """import json, os, subprocess, sys, time
from pathlib import Path
request = json.loads(sys.stdin.readline())
work = Path.cwd()
if request["message"] == "stop":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
    (work / "ready").write_text(f"{os.getpid()} {child.pid}")
    time.sleep(10)
else:
    (work / "ready").write_text(str(os.getpid()))
    until = time.monotonic() + 5
    while not (work / "release").exists() and time.monotonic() < until:
        time.sleep(0.02)
    print(json.dumps({"type":"response", "id":request["id"], "success":True}), flush=True)
    print(json.dumps({"type":"message_end", "message":{"role":"assistant",
        "stopReason":"stop", "content":[{"type":"text","text":"kept"}]}}), flush=True)
    print(json.dumps({"type":"agent_settled"}), flush=True)
"""
            )
            exe.chmod(0o700)
            config_path = root / "pi.json"
            config_path.write_text(
                json.dumps(
                    {
                        **PiConfig(
                            runtime_root=directory,
                            executable=str(exe),
                            run_timeout_seconds=10,
                            stream_idle_timeout_seconds=8,
                        ).model_dump(),
                        "api_key": "fixture-key",
                        "base_url": "https://model.invalid/v1",
                        "model": "fixture-model",
                    }
                )
            )

            async def dispatch(task_id):
                async with create_agent(
                    config_path=str(config_path), workspace=str(root / task_id), backend="pi"
                ) as bot:
                    if task_id == "stop":
                        result = await bot.run_with_subagents(task_id, session_key=task_id)
                    else:
                        result = await bot.run(task_id, session_key=task_id)
                    return result.content

            runner, sink = worker(dispatch)
            with ThreadPoolExecutor(max_workers=2) as pool:
                terminal = pool.submit(runner.process_task, task("stop"))
                sibling = pool.submit(runner.process_task, task("keep"))
                pgid, child = map(int, await_file(root / "stop" / "ready").split())
                keep_pid = int(await_file(root / "keep" / "ready"))
                self.assertTrue(live_process(pgid) and live_process(child))
                sink.terminal.set()
                self.assertIsNone(terminal.result(2))
                self.assertNotIn(pgid, children.pids)
                self.assertFalse(live_process(pgid) or live_process(child))
                self.assertTrue(live_process(keep_pid))
                self.assertFalse(sibling.done())
                self.assertEqual(len(list(root.glob("pi-agent-*"))), 1)
                (root / "keep" / "release").touch()
                self.assertEqual(sibling.result(3).output_yaml, "kept")
            self.assertFalse(list(root.glob("pi-agent-*")))
            self.assertEqual([entry.task_id for entry in sink.completed], ["keep"])

    def test_terminal_ack_cancels_real_nanobot_batched_model_transports(self):
        import openai

        names = ("stop-first", "stop-second", "stop-tool", "keep")
        entered = {name: threading.Event() for name in names}
        closed = {name: threading.Event() for name in names}
        exited = {name: threading.Event() for name in names}
        release = threading.Event()
        status = {}

        class ModelResponse(httpx.AsyncByteStream):
            def __init__(self, name, streamed):
                self.name = name
                self.streamed = streamed

            async def __aiter__(self):
                entered[self.name].set()
                async with asyncio.timeout(6):
                    while not release.is_set() or self.name != "keep":
                        await asyncio.sleep(0.02)
                if self.streamed:
                    body = {
                        "id": "mock",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": "fixture-model",
                        "choices": [
                            {
                                "index": 0,
                                "delta": {"content": "kept", "role": "assistant"},
                                "finish_reason": "stop",
                            }
                        ],
                    }
                    yield ("data: " + json.dumps(body) + "\n\ndata: [DONE]\n\n").encode()
                else:
                    yield json.dumps(
                        {
                            "id": "mock",
                            "object": "chat.completion",
                            "created": 1,
                            "model": "fixture-model",
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {"role": "assistant", "content": "kept"},
                                    "finish_reason": "stop",
                                }
                            ],
                        }
                    ).encode()

            async def aclose(self):
                closed[self.name].set()

        async def http(request):
            self.assertEqual(request.url.host, "model.invalid")
            body = json.loads(request.content)
            name = body["messages"][-1]["content"]
            status[name] = body.get("stream", False)
            if name == "stop-tool":
                call = {
                    "id": "exec-fixture",
                    "type": "function",
                    "function": {
                        "name": "exec",
                        "arguments": json.dumps(
                            {"command": """printf '%s' "$$" > tool.pid; exec sleep 10"""}
                        ),
                    },
                }
                entered[name].set()
                closed[name].set()
                if status[name]:
                    head = {
                        "id": "mock",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": "fixture-model",
                    }
                    delta = {"role": "assistant", "tool_calls": [{"index": 0, **call}]}
                    chunks = [
                        {**head, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
                        {
                            **head,
                            "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
                        },
                    ]
                    return httpx.Response(
                        200,
                        headers={"Content-Type": "text/event-stream"},
                        content="".join("data: " + json.dumps(chunk) + "\n\n" for chunk in chunks)
                        + "data: [DONE]\n\n",
                    )
                return httpx.Response(
                    200,
                    json={
                        "id": "mock",
                        "object": "chat.completion",
                        "created": 1,
                        "model": "fixture-model",
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "tool_calls": [call]},
                                "finish_reason": "tool_calls",
                            }
                        ],
                    },
                )
            return httpx.Response(
                200,
                stream=ModelResponse(name, status[name]),
                headers={
                    "Content-Type": "text/event-stream" if status[name] else "application/json"
                },
            )

        def model_client(**kwargs):
            kwargs["http_client"] = httpx.AsyncClient(
                transport=httpx.MockTransport(http), trust_env=False
            )
            return openai.AsyncOpenAI(**kwargs)

        with TemporaryDirectory() as directory:
            root = Path(directory)
            config_paths = {}
            for name in names:
                workspace = root / name
                workspace.mkdir()
                path = root / f"{name}.json"
                path.write_text(
                    json.dumps(
                        {
                            "agents": {
                                "defaults": {
                                    "model": "fixture-model",
                                    "provider": "custom",
                                    "workspace": str(workspace),
                                    "dream": {"enabled": False},
                                }
                            },
                            "providers": {
                                "custom": {
                                    "apiKey": "fixture-key",
                                    "apiBase": "https://model.invalid/v1",
                                    "apiType": "auto",
                                }
                            },
                        }
                    )
                )
                config_paths[name] = path

            async def call(name):
                path = config_paths[name]
                try:
                    async with create_agent(
                        config_path=str(path),
                        workspace=str(root / name),
                        backend="nanobot",
                        tools=("exec",) if name == "stop-tool" else (),
                    ) as bot:
                        return (await bot.run(name, session_key=name)).content
                finally:
                    exited[name].set()

            async def dispatch(task_id):
                if task_id == "stop":
                    await asyncio.gather(call("stop-first"), call("stop-second"), call("stop-tool"))
                    self.fail("The entire model batch must be cancelled")
                return await call("keep")

            runner, sink = worker(dispatch)
            with (
                patch(
                    "nanobot.providers.openai_compat_provider.AsyncOpenAI",
                    side_effect=model_client,
                ),
                ThreadPoolExecutor(max_workers=2) as pool,
            ):
                terminal = pool.submit(runner.process_task, task("stop"))
                sibling = pool.submit(runner.process_task, task("keep"))
                try:
                    self.assertTrue(all(event.wait(4) for event in entered.values()))
                    self.assertTrue(status["stop-first"] and status["stop-second"])
                    pid = int(await_file(root / "stop-tool" / "tool.pid"))
                    self.assertTrue(live_process(pid))
                    sink.terminal.set()
                    self.assertIsNone(terminal.result(2))
                    self.assertFalse(live_process(pid))
                    for name in ("stop-first", "stop-second", "stop-tool"):
                        self.assertTrue(closed[name].is_set(), name)
                        self.assertTrue(exited[name].is_set(), name)
                    self.assertFalse(sibling.done())
                    self.assertFalse(closed["keep"].is_set())
                finally:
                    release.set()
                self.assertEqual(sibling.result(3).output_yaml, "kept")
        self.assertEqual([entry.task_id for entry in sink.completed], ["keep"])
