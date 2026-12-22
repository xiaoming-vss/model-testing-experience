"""Consumer HTTP contracts for ADR 0053, using isolated transports and runtime directories."""

import asyncio
import hashlib
import json
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import quote

import httpx

from testing_agent_ai_worker.agent.cancellation import run_task_async
from testing_agent_ai_worker.app.bootstrap import build_task_runner, run_worker
from testing_agent_ai_worker.config.loader import load_settings
from testing_agent_ai_worker.config.models import LoggingConfig, PiConfig, Settings
from testing_agent_ai_worker.core.errors import ConfigError
from testing_agent_ai_worker.models.execution import (
    TaskCheckpoint,
    TaskProgress,
    TaskResult,
    TaskStatus,
)
from testing_agent_ai_worker.models.task import Task, TaskPayload
from testing_agent_ai_worker.platform.errors import TaskSourceError
from testing_agent_ai_worker.platform.http_client import PlatformHttpClient
from testing_agent_ai_worker.platform.protocol_json import canonical_json
from testing_agent_ai_worker.platform.result_sink import HeartbeatAck, HttpResultSink
from testing_agent_ai_worker.platform.task_paths import task_path
from testing_agent_ai_worker.platform.task_reads import (
    TaskReadLease,
    bind_task_reads,
    identity_valid,
    read_requirement_document,
    read_task_input,
)
from testing_agent_ai_worker.platform.task_source import PROTOCOL_CAPABILITIES, HttpClaimTaskSource
from testing_agent_ai_worker.worker.checkpoint_outbox import (
    CheckpointOutbox,
    checkpoint_digest,
)
from testing_agent_ai_worker.worker.lifecycle import WorkerLifecycle
from testing_agent_ai_worker.worker.outbox import ResultOutbox
from testing_agent_ai_worker.worker.poller import TaskPoller
from testing_agent_ai_worker.worker.runner import WorkerRunner

ORIGIN = "https://platform.test"
AI = "/internal/ai-worker/tasks"
TASK_PATH = f"{AI}/task"
STAGE = "case_names"
WORKER = "worker  west"
ATTEMPT = "attempt  5"
PROOF = "test-lease-proof-marker"
TOKEN = "test-worker-token-marker"
START = datetime(2026, 12, 10, tzinfo=UTC)


def claim(**fields):
    return {
        "taskId": "task",
        "attemptId": ATTEMPT,
        "leaseSeconds": 20,
        "taskType": "functional_case_generate",
        **fields,
    }


def snapshot():
    return {
        "taskType": "functional_case_generate",
        "currentStage": STAGE,
        "run": {"taskId": "task", "attemptId": ATTEMPT},
    }


def candidate(task):
    return TaskCheckpoint(
        task_id=task.task_id,
        attempt_id=task.attempt_id,
        current_stage=STAGE,
        intermediate_json_text='{"步骤":[1,1.0,"é"]}',
    )


def checkpoint_ack(payload, *, replayed=False):
    return {
        "taskId": payload["taskId"],
        "attemptId": payload["attemptId"],
        "stage": STAGE,
        "payloadDigest": checkpoint_digest(payload["configJson"], payload["resultSummaryJson"]),
        "accepted": True,
        "replayed": replayed,
    }


def heartbeat_ack(*, terminal=False):
    return {
        "taskId": "task",
        "workerId": WORKER,
        "renewed": not terminal,
        "terminal": terminal,
        "leaseExpiresAt": None if terminal else "2026-12-10T00:00:12.002Z",
    }


class Executor:
    def __init__(self, action):
        self.action = action

    def execute(self, task, started_at, reporter):
        return self.action(task, reporter)


class WorkerWireTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.root = Path(temp)
        self.client = PlatformHttpClient(ORIGIN, TOKEN, 3)
        self.result_sink = HttpResultSink(
            client=self.client,
            worker_id=WORKER,
            started_path_template=f"{AI}/{{task_id}}/started",
            heartbeat_path_template=f"{AI}/{{task_id}}/heartbeat",
            progress_path_template=f"{AI}/{{task_id}}/progress",
            completed_path_template=f"{AI}/{{task_id}}/completed",
        )
        self.results = ResultOutbox(
            self.root / "result-outbox",
            worker_id=WORKER,
            platform_url=ORIGIN,
            completed_path=self.result_sink.completed_path_template,
        )
        self.checkpoints = self.outbox()

    def outbox(self, *, worker=WORKER, client=None):
        return CheckpointOutbox(
            self.root / "checkpoint-outbox",
            worker_id=worker,
            client=client or self.client,
            progress_path=self.result_sink.progress_path_template,
            results=self.results,
        )

    def wire(self, handler):
        actual = httpx.AsyncClient
        return patch.object(
            httpx,
            "AsyncClient",
            side_effect=lambda **kwargs: actual(transport=httpx.MockTransport(handler), **kwargs),
        )

    def source(self, worker=WORKER):
        return HttpClaimTaskSource(
            self.client,
            AI + "/claim",
            AI + "/{task_id}/snapshot",
            AI + "/{task_id}/llm-credentials",
            worker,
        )

    def runner(self, action, *, interval=9):
        return WorkerRunner(
            executor=Executor(action),
            result_sink=self.result_sink,
            outbox=self.results,
            checkpoint_outbox=self.checkpoints,
            lifecycle=WorkerLifecycle(
                heartbeat_interval_seconds=interval,
                poll_interval_seconds=1,
                run_once=False,
            ),
        )

    def task(self, **overrides):
        return Task(
            **{
                "task_id": "task",
                "attempt_id": ATTEMPT,
                "worker_id": WORKER,
                "task_type": "functional_case_generate",
                "current_stage": STAGE,
                "lease_seconds": 20,
                "payload": TaskPayload(),
                "lease_proof": PROOF,
                "checkpoint_delivery_v1": True,
                **overrides,
            }
        )

    def settings(self, *, worker_id=WORKER):
        return Settings(
            worker={"worker_id": worker_id, "run_once": True, "poll_interval_seconds": 0},
            platform={"base_url": ORIGIN, "request_timeout_seconds": 2},
            agent={"backend": "pi", "pi": PiConfig(runtime_root=str(self.root / "runtime"))},
            logging=LoggingConfig(dir=str(self.root)),
        )

    def test_historical_report_id_keeps_negotiated_proof_and_heartbeat(self):
        report_id = "昨日测试报告?批次#1"
        encoded = quote(report_id, safe="")
        beat = threading.Event()
        completed = []

        def http(request):
            if request.url.path.endswith("/claim"):
                return httpx.Response(
                    200,
                    json=claim(
                        taskId=report_id,
                        taskType="test_report_generate",
                        llmConnectionId="model",
                        leaseProof=PROOF,
                        checkpointDeliveryVersion=1,
                        heartbeatAckVersion=1,
                    ),
                )
            self.assertTrue(request.url.raw_path.startswith(f"{AI}/{encoded}/".encode()))
            self.assertEqual(request.url.query, b"")
            if request.method == "GET":
                self.assertEqual(request.headers["X-Worker-Lease-Proof"], PROOF)
                self.assertEqual(request.headers["X-Attempt-Id"], ATTEMPT)
                if request.url.path.endswith("/snapshot"):
                    return httpx.Response(
                        200,
                        json={
                            "taskType": "test_report_generate",
                            "run": {"taskId": report_id, "attemptId": ATTEMPT},
                        },
                    )
                return httpx.Response(
                    200,
                    json={
                        "modelId": "local",
                        "apiKey": "fixture",
                        "baseUrl": "https://model.test/v1",
                    },
                )
            self.assertNotIn("X-Worker-Lease-Proof", request.headers)
            event = json.loads(request.content)
            self.assertEqual(event["attemptId"], ATTEMPT)
            if request.url.path.endswith("/heartbeat"):
                self.assertEqual(request.headers["X-AI-Heartbeat-Ack"], "1")
                beat.set()
                return httpx.Response(200, json={**heartbeat_ack(), "taskId": report_id})
            if request.url.path.endswith("/completed"):
                completed.append(event)
            return httpx.Response(204)

        def execute(task, reporter):
            reporter(TaskProgress(task_id=task.task_id, attempt_id=task.attempt_id))
            self.assertTrue(beat.wait(2))
            return TaskResult(
                task_id=task.task_id,
                attempt_id=task.attempt_id,
                status=TaskStatus.SUCCESS,
                started_at=START,
                finished_at=START,
            )

        with self.wire(http):
            task = self.source().poll_task()
            assert task is not None
            self.assertEqual(task.task_id, report_id)
            self.assertTrue(task.heartbeat_ack_v1 and task.checkpoint_delivery_v1)
            self.assertEqual(task.lease_proof, PROOF)
            self.runner(execute, interval=0.04).process_task(task)
        self.assertEqual(
            [(row["taskId"], row["status"]) for row in completed], [(report_id, "success")]
        )

    def test_legacy_worker_ids_keep_the_existing_identity_and_outbox_scope(self):
        for raw, v1 in (
            ("  工位西  ", False),
            ("  site,west  ", False),
            ("a" * 121, False),
            ("  " + "b" * 120 + " ", True),
            ("  site  west  ", True),
        ):
            with self.subTest(configured=raw):
                previous_identity = raw.strip()
                config = self.root / "worker.toml"
                config.write_text(f'[worker]\nworker_id = "{raw}"\n', encoding="utf-8")
                settings = load_settings(config)
                self.assertEqual(settings.worker.worker_id, previous_identity)
                requested = []
                completed = []

                def http(request):
                    if request.url.path.endswith("/claim"):
                        requested.append(json.loads(request.content))
                        return httpx.Response(204)
                    completed.append(json.loads(request.content))
                    return httpx.Response(204)

                old_outbox = ResultOutbox(
                    self.root / "result-outbox",
                    worker_id=previous_identity,
                    platform_url=ORIGIN,
                    completed_path=self.result_sink.completed_path_template,
                )
                old_outbox.save(
                    TaskResult(
                        task_id="old-task",
                        attempt_id="old-attempt",
                        status=TaskStatus.SUCCESS,
                        started_at=START,
                        finished_at=START,
                    ),
                    lease_deadline=time.monotonic() + 5,
                )
                runner = build_task_runner(
                    self.settings(worker_id=settings.worker.worker_id), client=self.client
                )
                source = self.source(settings.worker.worker_id)
                source.capabilities = ("existing", *PROTOCOL_CAPABILITIES)
                with self.wire(http):
                    source.poll_task()
                    runner.recover_outbox()
                self.assertEqual(
                    requested,
                    [
                        {
                            "workerId": previous_identity,
                            "capabilities": ["existing", *(PROTOCOL_CAPABILITIES if v1 else ())],
                        }
                    ],
                )
                self.assertEqual(
                    [(row["workerId"], row["attemptId"]) for row in completed],
                    [
                        (previous_identity, "old-attempt"),
                    ],
                )
                self.assertFalse(list(old_outbox.directory.glob("*.json")))

    def test_claim_reads_and_storage_keep_exact_identity_on_platform_only(self):
        content = "需求材料".encode()
        calls = []

        def http(request):
            calls.append(request.url.path)
            if request.url.path.endswith("/claim"):
                body = json.loads(request.content)
                self.assertEqual(body["workerId"], WORKER)
                self.assertEqual(body["capabilities"], list(PROTOCOL_CAPABILITIES))
                return httpx.Response(
                    200,
                    json=claim(
                        leaseProof=PROOF,
                        llmConnectionId="model",
                        checkpointDeliveryVersion=1,
                        heartbeatAckVersion=1,
                    ),
                )
            if request.url.host == "objects.test":
                self.assertEqual(
                    set(request.headers)
                    & {
                        "x-worker-token",
                        "x-worker-lease-proof",
                        "x-worker-id",
                        "x-attempt-id",
                    },
                    set(),
                )
                return httpx.Response(200, content=content)
            if request.method != "GET":
                self.assertNotIn("x-worker-lease-proof", request.headers)
                return httpx.Response(204)
            self.assertEqual(request.headers["X-Worker-Token"], TOKEN)
            self.assertEqual(request.headers["X-Worker-Id"], WORKER)
            self.assertEqual(request.headers["X-Attempt-Id"], ATTEMPT)
            self.assertEqual(request.headers["X-Worker-Lease-Proof"], PROOF)
            if request.url.path.endswith("/snapshot"):
                return httpx.Response(200, json=snapshot())
            if request.url.path.endswith("/llm-credentials"):
                return httpx.Response(
                    200,
                    json={
                        "modelId": "local",
                        "apiKey": "fixture",
                        "baseUrl": "https://model.test/v1",
                    },
                )
            if request.url.path.endswith("/requirement-document"):
                return httpx.Response(
                    200,
                    json={
                        "url": "https://objects.test/object?signature=test",
                        "size": len(content),
                        "sha256": hashlib.sha256(content).hexdigest(),
                    },
                )
            return httpx.Response(200, json={"authorized": True})

        def execute(_task, _reporter):
            for endpoint in ("gitlab-credentials", "ui-surface-browser"):
                self.assertEqual(
                    read_task_input(self.client, f"{ORIGIN}{TASK_PATH}/{endpoint}"),
                    {"authorized": True},
                )
            self.assertEqual(
                read_requirement_document(self.client, f"{TASK_PATH}/requirement-document"),
                content,
            )

        with self.wire(http):
            task = self.source().poll_task()
            self.assertIsNotNone(task)
            self.assertTrue(task.checkpoint_delivery_v1)
            self.assertTrue(task.heartbeat_ack_v1)
            self.assertEqual(task.payload.llm_credentials.model, "local")
            self.assertNotIn(PROOF, repr(task))
            self.assertNotIn(PROOF, task.model_dump_json())
            self.runner(execute).process_task(task)
        self.assertEqual(
            calls,
            [
                f"{AI}/claim",
                f"{TASK_PATH}/snapshot",
                f"{TASK_PATH}/llm-credentials",
                f"{TASK_PATH}/started",
                f"{TASK_PATH}/gitlab-credentials",
                f"{TASK_PATH}/ui-surface-browser",
                f"{TASK_PATH}/requirement-document",
                "/object",
            ],
        )

    def test_bad_origins_and_redirect_prevent_cross_origin_credentials(self):
        calls = []

        def http(request):
            calls.append(request.url)
            return httpx.Response(307, headers={"Location": "https://objects.test/redirect"})

        with (
            self.wire(http),
            bind_task_reads(TaskReadLease(WORKER, ATTEMPT, PROOF, lambda: time.monotonic() + 10)),
        ):
            for url in (
                "//objects.test/input",
                "http://platform.test/input",
                "https://platform.test:444/input",
                "https://platform.test@objects.test/input",
            ):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    read_task_input(self.client, url)
            with self.assertRaises(httpx.HTTPStatusError):
                read_task_input(self.client, "/redirect")
        self.assertEqual(calls, [httpx.URL(ORIGIN + "/redirect")])

    def test_input_statuses_immediately_discard_claim_or_complete_only_for_protocol_error(self):
        for status in (400, 401, 403, 404, 409, 410, 422):
            for endpoint in ("snapshot", "llm-credentials"):
                with self.subTest(status=status, endpoint=endpoint):
                    calls = []

                    def http(request):
                        kind = request.url.path.rsplit("/", 1)[1]
                        calls.append(kind)
                        if kind == "claim":
                            return httpx.Response(200, json=claim(llmConnectionId="model"))
                        if kind == endpoint:
                            return httpx.Response(status, json={"message": TOKEN})
                        return httpx.Response(200, json=snapshot())

                    with self.wire(http):
                        if status in (400, 422) and endpoint == "snapshot":
                            with self.assertRaises(TaskSourceError):
                                self.source().poll_task()
                        else:
                            task = self.source().poll_task()
                            if status in (400, 422):
                                self.assertTrue(task.credential_error)
                                self.assertNotIn(TOKEN, task.credential_error)
                            else:
                                self.assertIsNone(task)
                    self.assertEqual(calls.count(endpoint), 1)
                    self.assertEqual(calls[-1], endpoint)

    def test_input_retries_share_claim_cutoff_and_legacy_credentials_read(self):
        calls = []
        attempt = 0

        def http(request):
            nonlocal attempt
            path = request.url.path
            calls.append(path)
            if path.endswith("/claim"):
                return httpx.Response(200, json=claim(llmConnectionId="model"))
            self.assertNotIn("x-worker-lease-proof", request.headers)
            if path.endswith("/snapshot"):
                attempt += 1
                if attempt == 1:
                    return httpx.Response(429)
                if attempt == 2:
                    raise httpx.ReadError("disconnected", request=request)
                return httpx.Response(200, json=snapshot())
            return httpx.Response(
                200,
                json={
                    "modelId": "local",
                    "apiKey": "fixture",
                    "baseUrl": "https://model.test/v1",
                },
            )

        with (
            self.wire(http),
            patch("testing_agent_ai_worker.platform.task_reads.time.sleep"),
            patch.object(
                PlatformHttpClient, "get", autospec=True, side_effect=PlatformHttpClient.get
            ) as get,
        ):
            task = self.source().poll_task()
        self.assertFalse(task.heartbeat_ack_v1)
        self.assertFalse(task.checkpoint_delivery_v1)
        self.assertEqual(calls.count(f"{TASK_PATH}/snapshot"), 3)
        self.assertEqual(
            {call.kwargs["deadline_monotonic"] for call in get.call_args_list},
            {task.lease_deadline_monotonic},
        )

    def test_delayed_read_rejection_cannot_be_swallowed_by_executor(self):
        calls = []
        bodies_read = []

        class RejectedBody(httpx.AsyncByteStream):
            async def __aiter__(self):
                bodies_read.append(True)
                raise AssertionError("A known rejection should not wait for the upstream body")
                yield b""

        def http(request):
            calls.append(request.url.path)
            if request.method == "GET":
                return httpx.Response(403, stream=RejectedBody())
            return httpx.Response(204)

        def execute(_task, reporter):
            try:
                read_task_input(self.client, f"{TASK_PATH}/gitlab-credentials")
            except Exception:
                self.fail("Ordinary executor error handling swallowed lease loss")
            reporter(TaskProgress(task_id="task", current_stage=STAGE))

        with self.wire(http):
            self.assertIsNone(self.runner(execute).process_task(self.task()))
        self.assertEqual(calls, [f"{TASK_PATH}/started", f"{TASK_PATH}/gitlab-credentials"])
        self.assertFalse(list(self.results.directory.glob("*")))
        self.assertFalse(bodies_read)

    def test_identity_matches_ascii_production_vectors(self):
        for value in ("w !", "a  b", "x[]~", "x" * 120):
            with self.subTest(value=value):
                self.assertTrue(identity_valid(value, 120))
        for value in ("", " x", "x ", "x\tz", "a,b", "中", "x\x7f", "x" * 121):
            with self.subTest(value=value):
                self.assertFalse(identity_valid(value, 120))

    def test_legacy_task_paths_encode_dot_segments_without_url_normalization(self):
        for task_id, segment in ((".", b"%2E"), ("..", b"%2E%2E"), ("旧%2F", b"%E6%97%A7%252F")):
            with self.subTest(task_id=task_id):
                url = ORIGIN + task_path(f"{AI}/{{task_id}}/snapshot", task_id)
                self.assertEqual(
                    httpx.URL(url).raw_path, AI.encode() + b"/" + segment + b"/snapshot"
                )

    def test_heartbeat_modes_and_strict_ack_combinations(self):
        for status, body, version, valid in (
            (204, None, False, True),
            (204, None, True, False),
            (200, heartbeat_ack(), True, True),
            (200, heartbeat_ack(terminal=True), True, True),
            (200, {**heartbeat_ack(), "terminal": True}, True, False),
            (200, {**heartbeat_ack(), "leaseExpiresAt": "2026-12-10 00:00:12"}, True, False),
            (200, {**heartbeat_ack(), "renewed": 1}, True, False),
            (200, {**heartbeat_ack(), "workerId": "other"}, True, False),
            (200, {**heartbeat_ack(), "taskId": "other"}, True, False),
            (
                200,
                {**heartbeat_ack(terminal=True), "leaseExpiresAt": "2026-12-10T01:02:03Z"},
                True,
                False,
            ),
        ):
            with self.subTest(status=status, body=body, version=version):

                def http(request):
                    self.assertEqual(
                        request.headers.get("X-AI-Heartbeat-Ack"), "1" if version else None
                    )
                    self.assertEqual(json.loads(request.content)["attemptId"], ATTEMPT)
                    return httpx.Response(status, json=body) if body else httpx.Response(status)

                with self.wire(http):
                    args = ("task", ATTEMPT, START.isoformat())
                    if not valid:
                        with self.assertRaises(ValueError):
                            self.result_sink.send_heartbeat(*args, ack_v1=version)
                        continue
                    ack = self.result_sink.send_heartbeat(*args, ack_v1=version)
                    if version:
                        self.assertIsInstance(ack, HeartbeatAck)
                        self.assertEqual(ack.terminal, body["terminal"])
                    else:
                        self.assertIsNone(ack)

    def test_performance_intermediate_stages_are_persisted(self):
        for stage in ("perf_scenarios", "perf_plans"):
            with self.subTest(stage=stage), ExitStack() as locks:
                task = self.task(task_type="perf_case_generate", current_stage=stage)
                checkpoint = candidate(task).model_copy(update={"current_stage": stage})
                path, entry = self.checkpoints.stage(
                    task,
                    checkpoint,
                    started_at=START,
                    cutoff=time.monotonic() + 10,
                    locks=locks,
                    stopped=lambda: False,
                )
                self.assertTrue(path.is_file())
                self.assertEqual(entry.stage, stage)

    def test_checkpoint_digest_matches_production_golden_vectors(self):
        fixture = (
            Path(__file__).resolve().parents[4]
            / "docs/control-plane/records/worker-checkpoint-digest-v1.json"
        )
        for vector in json.loads(fixture.read_text(encoding="utf-8")):
            with self.subTest(digest=vector["payloadDigest"]):
                payload = {field: vector[field] for field in ("configJson", "resultSummaryJson")}
                self.assertEqual(canonical_json(payload).decode(), vector["canonicalUtf8"])
                self.assertEqual(
                    checkpoint_digest(payload["configJson"], payload["resultSummaryJson"]),
                    vector["payloadDigest"],
                )

    def test_post_is_durable_and_replays_the_same_candidate_after_response_loss(self):
        posts = []

        def http(request):
            if request.url.path.endswith("/started"):
                return httpx.Response(204)
            self.assertEqual(request.url.path, f"{TASK_PATH}/checkpoints/{STAGE}")
            self.assertEqual(request.method, "POST")
            self.assertNotIn("X-Worker-Lease-Proof", request.headers)
            body = json.loads(request.content)
            stored = next(self.checkpoints.directory.glob("*.json"))
            self.assertEqual(stored.stat().st_mode & 0o777, 0o600)
            self.assertEqual(stored.parent.stat().st_mode & 0o777, 0o700)
            record = stored.read_text()
            self.assertNotIn(PROOF, record)
            self.assertNotIn(TOKEN, record)
            posts.append(body)
            self.assertEqual(json.loads(record)["checkpoint"]["sends"], len(posts))
            if len(posts) == 1:
                raise httpx.ReadError("response dropped after commit", request=request)
            return httpx.Response(200, json=checkpoint_ack(body, replayed=True))

        with self.wire(http):
            self.runner(lambda task, reporter: reporter.checkpoint(candidate(task))).process_task(
                self.task()
            )
        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[0], posts[1])
        self.assertEqual(posts[0]["workerId"], WORKER)
        self.assertEqual(posts[0]["attemptId"], ATTEMPT)
        self.assertFalse(list(self.checkpoints.directory.glob("*")))

    def test_bad_ack_uses_one_receipt_query_and_never_falls_back(self):
        for bad in ("duplicate", "identity", "digest", "accepted", "replayed"):
            with self.subTest(bad=bad):
                path = f"{TASK_PATH}/checkpoints/{STAGE}"
                calls = []
                receipt = {}

                def http(request):
                    if request.url.path.endswith("/started"):
                        return httpx.Response(204)
                    calls.append((request.method, request.url.path))
                    if request.method == "POST":
                        receipt.update(checkpoint_ack(json.loads(request.content), replayed=True))
                        ack = dict(receipt)
                        if bad == "duplicate":
                            return httpx.Response(
                                200, content=json.dumps(ack)[:-1] + ',"accepted":true}'
                            )
                        field, value = {
                            "identity": ("taskId", "other"),
                            "digest": ("payloadDigest", "0" * 64),
                            "accepted": ("accepted", 1),
                            "replayed": ("replayed", "true"),
                        }[bad]
                        ack[field] = value
                        return httpx.Response(200, json=ack)
                    self.assertEqual(request.headers["X-Worker-Id"], WORKER)
                    self.assertEqual(request.headers["X-Attempt-Id"], ATTEMPT)
                    self.assertEqual(
                        request.headers["X-Checkpoint-Digest"], receipt["payloadDigest"]
                    )
                    return httpx.Response(200, json=receipt)

                with self.wire(http):
                    self.runner(
                        lambda task, reporter: reporter.checkpoint(candidate(task))
                    ).process_task(self.task())
                    self.outbox().recover(stopped=lambda: False)
                    self.outbox().recover(stopped=lambda: False)
                self.assertEqual(calls, [("POST", path), ("GET", path)])
                self.assertFalse(list(self.checkpoints.directory.glob("*")))

    def test_legacy_checkpoint_204_and_ambiguous_loss_use_only_one_patch(self):
        for lost in (False, True):
            with self.subTest(lost=lost):
                calls = []

                def http(request):
                    if request.url.path.endswith("/started"):
                        return httpx.Response(204)
                    calls.append((request.method, request.url.path))
                    body = json.loads(request.content)
                    self.assertEqual(body["stageStatus"], "waiting_review")
                    self.assertEqual(
                        body["configJson"], candidate(self.task()).intermediate_json_text
                    )
                    if lost:
                        raise httpx.ReadError("lost response", request=request)
                    return httpx.Response(204)

                with self.wire(http):
                    self.runner(
                        lambda task, reporter: reporter.checkpoint(candidate(task))
                    ).process_task(self.task(checkpoint_delivery_v1=False))
                    self.outbox().recover(stopped=lambda: False)
                self.assertEqual(calls, [("PATCH", f"{TASK_PATH}/progress")])
                files = list(self.checkpoints.directory.glob("*.rejected"))
                self.assertEqual(len(files), int(lost))
                if lost:
                    self.assertEqual(
                        json.loads(files[0].read_bytes())["checkpoint"]["state"], "unknown"
                    )

    def test_validation_rejection_is_recovered_by_final_result_outbox_with_fixed_event(self):
        for status in (400, 422):
            with self.subTest(status=status):
                calls = []
                posted_result = []
                task = self.task(task_id=f"task-{status}", attempt_id=f"attempt-{status}")

                def http(request):
                    calls.append(request.url.path)
                    if "/checkpoints/" in request.url.path:
                        return httpx.Response(status, json={"message": PROOF})
                    if request.url.path.endswith("/completed"):
                        posted_result.append(json.loads(request.content))
                    return httpx.Response(204)

                runner = self.runner(lambda task, reporter: reporter.checkpoint(candidate(task)))
                with (
                    self.wire(http),
                    patch.object(
                        self.results, "save", side_effect=OSError("simulated disk failure")
                    ),
                ):
                    runner.process_task(task)
                pending = next(self.checkpoints.directory.glob("*.json"))
                rejection = json.loads(pending.read_bytes())["checkpoint"]
                self.assertEqual(rejection["state"], "validation_rejected")
                self.assertEqual(rejection["status"], status)
                self.assertFalse(posted_result)
                with self.wire(http):
                    self.outbox().recover(stopped=lambda: False)
                    self.outbox().recover(stopped=lambda: False)
                    runner.recover_outbox()
                    runner.recover_outbox()
                self.assertEqual(len(posted_result), 1)
                self.assertEqual(posted_result[0]["status"], "failed")
                self.assertEqual(posted_result[0]["taskId"], task.task_id)
                self.assertEqual(posted_result[0]["attemptId"], task.attempt_id)
                self.assertEqual(
                    posted_result[0]["finishedAt"], rejection["failed_at"].replace("Z", "+00:00")
                )
                self.assertNotIn(PROOF, json.dumps(posted_result))
                self.assertEqual(posted_result[0]["configJson"], "")
                self.assertEqual(sum("/checkpoints/" in path for path in calls), 1)

    def test_restart_after_failure_write_or_delivery_before_checkpoint_commit(self):
        for response in (None, 204, 404, 409):
            with self.subTest(response=response):
                task = self.task(task_id=f"task-{response}", attempt_id=f"attempt-{response}")
                completed = []
                posts = []

                def http(request):
                    if "/checkpoints/" in request.url.path:
                        posts.append(request.url.path)
                        return httpx.Response(422)
                    if request.url.path.endswith("/completed"):
                        completed.append(json.loads(request.content))
                        return httpx.Response(response or 204)
                    return httpx.Response(204)

                runner = self.runner(lambda task, reporter: reporter.checkpoint(candidate(task)))
                persist = self.checkpoints._persist

                def crash(path, entry, cutoff):
                    if entry.state == "failure_saved":
                        if response is not None:
                            runner.recover_outbox()
                        raise OSError("crash before checkpoint commit")
                    persist(path, entry, cutoff)

                with self.wire(http):
                    with patch.object(self.checkpoints, "_persist", side_effect=crash):
                        runner.process_task(task)
                    pending = next(self.checkpoints.directory.glob("*.json"))
                    self.assertEqual(
                        json.loads(pending.read_bytes())["checkpoint"]["state"],
                        "validation_rejected",
                    )
                    self.assertEqual(len(completed), int(response is not None))
                    self.results = ResultOutbox(
                        self.root / "result-outbox",
                        worker_id=WORKER,
                        platform_url=ORIGIN,
                        completed_path=self.result_sink.completed_path_template,
                    )
                    self.checkpoints = self.outbox()
                    with patch.object(
                        self.results, "_write_entry", side_effect=AssertionError("duplicate write")
                    ) as write:
                        self.checkpoints.recover(stopped=lambda: False)
                        write.assert_not_called()
                    self.runner(None).recover_outbox()
                    self.checkpoints.recover(stopped=lambda: False)
                    self.runner(None).recover_outbox()
                self.assertEqual(len(posts), 1)
                self.assertEqual(len(completed), 1)
                self.assertEqual(completed[0]["attemptId"], task.attempt_id)
                self.assertFalse(pending.exists())
                self.assertFalse(list(self.results.directory.glob("*.json")))

    def test_checkpoint_disk_failure_sends_fixed_failure_without_candidate(self):
        completed = []

        def http(request):
            if request.url.path.endswith("/completed"):
                completed.append(json.loads(request.content))
            else:
                self.assertTrue(request.url.path.endswith("/started"))
            return httpx.Response(204)

        with (
            self.wire(http),
            patch.object(self.checkpoints, "_write_entry", side_effect=OSError(PROOF)),
        ):
            self.runner(lambda task, reporter: reporter.checkpoint(candidate(task))).process_task(
                self.task()
            )
        self.assertEqual(len(completed), 1)
        self.assertEqual(completed[0]["status"], "failed")
        self.assertEqual(completed[0]["configJson"], "")
        self.assertNotIn(PROOF, json.dumps(completed))

    def test_run_once_sends_handoff_from_checkpoint_rejection_after_empty_result_scan(self):
        for status, completion_status in ((400, 204), (422, 204), (422, 503)):
            with self.subTest(status=status, completion_status=completion_status):
                claims, posts, completed = [], [], []
                startup_recovered = threading.Event()
                skipped, release = threading.Event(), threading.Event()
                task_id = f"reject-{status}-{completion_status}"
                entry_lock = self.results._entry_lock

                @contextmanager
                def pause_handoff(path, *, blocking=False, create=False):
                    with entry_lock(path, blocking=blocking, create=create) as acquired:
                        if not acquired and path.name.startswith(task_id + "."):
                            skipped.set()
                        yield acquired
                        if blocking and path.name.startswith(task_id + "."):
                            assert release.wait(4), "test handoff did not release"

                async def http(request):
                    if request.url.path.endswith("/claim"):
                        claims.append(request)
                        if len(claims) == 1:
                            assert await asyncio.to_thread(startup_recovered.wait, 2)
                            return httpx.Response(
                                200,
                                json=claim(
                                    taskId=task_id,
                                    checkpointDeliveryVersion=1,
                                ),
                            )
                        return httpx.Response(204)
                    if request.url.path.endswith("/snapshot"):
                        return httpx.Response(200, json=snapshot())
                    if "/checkpoints/" in request.url.path:
                        posts.append(json.loads(request.content))
                        return httpx.Response(status, json={"message": PROOF})
                    if request.url.path.endswith("/completed"):
                        completed.append(json.loads(request.content))
                        return httpx.Response(completion_status)
                    return httpx.Response(204)

                runner = self.runner(lambda task, reporter: reporter.checkpoint(candidate(task)))
                real_recover = runner.recover_outbox

                def recover(*, stopped):
                    result = real_recover(stopped=stopped)
                    startup_recovered.set()
                    return result

                with (
                    self.wire(http),
                    patch.object(runner, "recover_outbox", side_effect=recover),
                    patch.object(self.results, "_entry_lock", pause_handoff),
                    ThreadPoolExecutor() as pool,
                ):
                    finish = pool.submit(
                        run_worker,
                        settings=self.settings(),
                        poller=TaskPoller(self.source()),
                        task_runner=runner,
                        printer=lambda _value: None,
                        sleep=lambda _value: None,
                    )
                    try:
                        self.assertTrue(skipped.wait(3), "recovery did not see the locked handoff")
                        self.assertEqual(completed, [])
                    finally:
                        release.set()
                    self.assertEqual(finish.result(5), 0)
                self.assertEqual(len(posts), 1)
                self.assertEqual(len(completed), 1)
                failure = completed[0]
                self.assertEqual(failure["taskId"], posts[0]["taskId"])
                self.assertEqual(failure["attemptId"], posts[0]["attemptId"])
                self.assertEqual(failure["status"], "failed")
                self.assertEqual(failure["configJson"], "")
                self.assertNotIn(PROOF, json.dumps(failure))
                files = list(self.results.directory.glob("*.json"))
                self.assertEqual(len(files), int(completion_status == 503))
                if files:
                    saved = json.loads(files[0].read_bytes())["result"]
                    self.assertEqual(
                        datetime.fromisoformat(saved["finished_at"]),
                        datetime.fromisoformat(failure["finishedAt"]),
                    )

    def test_bad_checkpoint_route_diagnoses_active_and_recovered_entries(self):
        marker = "SECRET-MARKER"
        malformed = f"{AI}/{{{marker}}}/progress"
        config = self.root / "worker.toml"
        config.write_text(f'[platform]\ntask_progress_path = "{malformed}"\n', encoding="utf-8")
        with self.assertRaises(ConfigError) as error:
            load_settings(config)
        self.assertIn("task_progress_path", str(error.exception))
        self.assertNotIn(marker, str(error.exception))

        self.checkpoints.progress_path = malformed
        completed = []

        def http(request):
            if request.url.path.endswith("/started") or request.url.path.endswith("/claim"):
                return httpx.Response(204)
            self.assertTrue(request.url.path.endswith("/checkpoints/case_names"))
            payload = json.loads(request.content)
            completed.append(payload["taskId"])
            return httpx.Response(200, json=checkpoint_ack(payload))

        runner = self.runner(lambda task, reporter: reporter.checkpoint(candidate(task)))
        active = self.task(task_id="active-legacy", checkpoint_delivery_v1=False)
        with (
            self.wire(http),
            self.assertLogs("testing_agent_ai_worker.worker.checkpoint_outbox", "WARNING") as logs,
        ):
            runner.process_task(active)
            with ExitStack() as locks:
                bad = self.task(
                    task_id="restarted-legacy",
                    current_stage="api_design",
                    checkpoint_delivery_v1=False,
                )
                self.checkpoints.stage(
                    bad,
                    candidate(bad).model_copy(update={"current_stage": "api_design"}),
                    started_at=START,
                    cutoff=time.monotonic() + 15,
                    locks=locks,
                    stopped=lambda: False,
                )
                good = self.task(task_id="restarted-v1")
                self.checkpoints.stage(
                    good,
                    candidate(good),
                    started_at=START,
                    cutoff=time.monotonic() + 15,
                    locks=locks,
                    stopped=lambda: False,
                )
            self.assertEqual(
                run_worker(
                    settings=self.settings(),
                    poller=TaskPoller(self.source()),
                    task_runner=runner,
                    printer=lambda _value: None,
                ),
                0,
            )
        self.assertEqual(completed, ["restarted-v1"])
        diagnostics = [
            json.loads(path.read_bytes())["checkpoint"]
            for path in self.checkpoints.directory.glob("*.rejected")
        ]
        self.assertCountEqual(
            [(entry["task_id"], entry["state"], entry["sends"]) for entry in diagnostics],
            [("active-legacy", "route_invalid", 1), ("restarted-legacy", "route_invalid", 1)],
        )
        self.assertNotIn(marker, "\n".join(logs.output))
        self.assertEqual(len(logs.output), 2)

    def test_terminal_ack_releases_blocked_progress_transport_and_preserves_sibling(self):
        waiting = threading.Event()
        closed = threading.Event()
        completed = []

        class PendingProgress(httpx.AsyncByteStream):
            async def __aiter__(self):
                waiting.set()
                await asyncio.sleep(30)
                yield b"{}"

            async def aclose(self):
                closed.set()

        def http(request):
            body = json.loads(request.content)
            if request.url.path.endswith("/heartbeat"):
                heartbeat = heartbeat_ack(
                    terminal=waiting.is_set() and request.url.path.startswith(TASK_PATH + "/")
                )
                heartbeat["taskId"] = request.url.path.split("/")[-2]
                return httpx.Response(200, json=heartbeat)
            if request.url.path == f"{TASK_PATH}/progress":
                return httpx.Response(200, stream=PendingProgress())
            if request.url.path.endswith("/completed"):
                completed.append(body)
            return httpx.Response(204)

        def execute(task, reporter):
            async def workflow():
                reporter(TaskProgress(task_id=task.task_id, attempt_id=task.attempt_id))
                return TaskResult(
                    task_id=task.task_id,
                    attempt_id=task.attempt_id,
                    status=TaskStatus.SUCCESS,
                    started_at=START,
                    finished_at=START,
                )

            return run_task_async(workflow())

        runner = self.runner(execute, interval=0.04)
        with self.wire(http), ThreadPoolExecutor(2) as pool:
            stopped_task = pool.submit(runner.process_task, self.task(heartbeat_ack_v1=True))
            self.assertTrue(waiting.wait(2))
            sibling = pool.submit(
                runner.process_task, self.task(task_id="sibling", heartbeat_ack_v1=True)
            )
            self.assertIsNone(stopped_task.result(1))
            self.assertTrue(closed.wait(1))
            self.assertEqual(sibling.result(1).status, TaskStatus.SUCCESS)
        self.assertEqual([entry["taskId"] for entry in completed], ["sibling"])
        self.assertFalse(list(self.results.directory.glob("*.json")))

    def test_v1_checkpoint_never_sends_ambiguous_json_or_reserved_summary(self):
        for config, summary in (
            ('{"nested":{"x":1,"x":2}}', ""),
            ('{"x":1e999}', ""),
            ('{"x":NaN}', ""),
            ('{"x":1}', '{"_checkpointReceiptV1":null}'),
        ):
            with self.subTest(config=config, summary=summary):
                calls = []

                def http(request):
                    calls.append(request.url.path)
                    return httpx.Response(204)

                def execute(task, reporter):
                    reporter.checkpoint(
                        candidate(task).model_copy(
                            update={
                                "intermediate_json_text": config,
                                "result_summary_json": summary,
                            }
                        )
                    )

                with self.wire(http):
                    self.runner(execute).process_task(self.task())
                self.assertEqual(calls, [f"{TASK_PATH}/started", f"{TASK_PATH}/completed"])
                self.assertFalse(list(self.checkpoints.directory.glob("*.json")))

    def test_v1_rejection_never_downgrades_or_synthesizes_failure(self):
        for status, code, query in ((404, 0, True), (409, 4191, False), (410, 410, False)):
            with self.subTest(status=status, code=code):
                calls = []
                task = self.task(task_id=f"task-{status}")

                def http(request):
                    if request.url.path.endswith("/started"):
                        return httpx.Response(204)
                    calls.append((request.method, request.url.path))
                    return httpx.Response(status, json={"code": code})

                with self.wire(http):
                    self.runner(
                        lambda task, reporter: reporter.checkpoint(candidate(task))
                    ).process_task(task)
                    self.outbox().recover(stopped=lambda: False)
                url = f"{AI}/{task.task_id}/checkpoints/{STAGE}"
                expected = [("POST", url)]
                if query:
                    expected.append(("GET", url))
                self.assertEqual(calls, expected)
                self.assertFalse(list(self.results.directory.glob("*.json")))
        diagnostics = [
            json.loads(file.read_bytes())["checkpoint"]["state"]
            for file in self.checkpoints.directory.glob("*.rejected")
        ]
        self.assertCountEqual(diagnostics, ["unknown", "conflict", "rejected"])

    def test_restart_reuses_attempt_budget_clock_scope_and_original_cutoff(self):
        cutoff = time.monotonic() + 10
        task = self.task()
        calls = []

        def http(request):
            calls.append(request.method)
            return httpx.Response(503 if request.method == "POST" else 404)

        with self.wire(http), ExitStack() as locks:
            path, entry = self.checkpoints.stage(
                task,
                candidate(task),
                started_at=START,
                cutoff=cutoff,
                locks=locks,
                stopped=lambda: False,
            )
            # A crashed process had already reserved two sends.
            entry.sends = 2
            self.checkpoints._persist(path, entry, cutoff)
            self.outbox().recover(stopped=lambda: False)
        wrong_platform = PlatformHttpClient("https://other-platform.test", TOKEN, 3)
        with self.wire(http):
            self.outbox(worker="other").recover(stopped=lambda: False)
            self.outbox(client=wrong_platform).recover(stopped=lambda: False)
            with patch(
                "testing_agent_ai_worker.worker.outbox._clock_identity", return_value="other boot"
            ):
                self.outbox().recover(stopped=lambda: False)
            self.assertFalse(calls)
            self.outbox().recover(stopped=lambda: False)
            self.outbox().recover(stopped=lambda: False)
        self.assertEqual(calls, ["POST", "GET"])
        record = json.loads(path.with_suffix(".rejected").read_bytes())
        self.assertEqual(record["leaseDeadlineMonotonic"], cutoff)
        self.assertEqual(record["checkpoint"]["sends"], 3)
        self.assertTrue(record["checkpoint"]["checked"])
        self.assertEqual(record["checkpoint"]["state"], "unknown")

    def test_expired_in_flight_checkpoint_only_gets_receipt_and_is_retained(self):
        calls = []
        task = self.task()

        def http(request):
            calls.append(request.method)
            return httpx.Response(404)

        with ExitStack() as locks:
            path, entry = self.checkpoints.stage(
                task,
                candidate(task),
                started_at=START,
                cutoff=time.monotonic() + 10,
                locks=locks,
                stopped=lambda: False,
            )
            entry.sends = 1
            self.checkpoints._persist(path, entry, time.monotonic() - 1)
        with self.wire(http):
            self.outbox().recover(stopped=lambda: False)
        rejected = path.with_suffix(".rejected")
        self.assertEqual(calls, ["GET"])
        self.assertTrue(rejected.exists())
        self.checkpoints.sweep(now=datetime.now(UTC) + timedelta(days=6))
        self.assertTrue(rejected.exists())
        self.checkpoints.sweep(now=datetime.now(UTC) + timedelta(days=8))
        self.assertFalse(rejected.exists())

    def test_terminal_heartbeat_releases_slot_while_inflight_post_is_verified_in_recovery(self):
        posted = threading.Event()
        confirmed = threading.Event()
        calls = []
        receipt = {}

        async def http(request):
            calls.append((request.method, request.url.path))
            if request.url.path.endswith("/started"):
                return httpx.Response(204)
            if request.url.path.endswith("/heartbeat"):
                return httpx.Response(200, json=heartbeat_ack(terminal=posted.is_set()))
            if request.method == "POST":
                receipt.update(checkpoint_ack(json.loads(request.content), replayed=True))
                posted.set()
                await asyncio.sleep(30)
                self.fail("The task must release its slot before the POST response")
            confirmed.set()
            return httpx.Response(200, json=receipt)

        runner = self.runner(
            lambda task, reporter: reporter.checkpoint(candidate(task)), interval=0.03
        )
        with self.wire(http), ThreadPoolExecutor() as pool:
            task = self.task(heartbeat_ack_v1=True)
            future = pool.submit(runner.process_task, task)
            self.assertTrue(posted.wait(2))
            self.assertIsNone(future.result(1))
            self.assertFalse(confirmed.is_set())
            self.outbox().recover(stopped=lambda: False)
        self.assertTrue(confirmed.is_set())
        self.assertEqual(
            [method for method, path in calls if "/checkpoints/" in path], ["POST", "GET"]
        )
        self.assertNotIn(("POST", f"{TASK_PATH}/completed"), calls)
        self.assertFalse(list(self.checkpoints.directory.glob("*")))
