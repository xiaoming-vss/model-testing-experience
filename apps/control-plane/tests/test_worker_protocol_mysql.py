"""Check the real queue and attempt locks used by the Worker protocol."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from support.ai_execution import AsyncSessionAdapter, seed_task
from support.api_run_scope import seed, services
from support.direct_stage_storage import TRACEABLE_CONFIG, TRACEABLE_POINTS, TRACEABLE_SOURCE
from support.mysql_initialization import clean_schema as clean_schema
from support.mysql_initialization import mysql as mysql
from support.mysql_initialization import sessions as sessions
from support.mysql_initialization import wait_for_lock_wait
from support.worker_contract import worker_settings

from testing_agent.app import create_app
from testing_agent.core.config import get_settings
from testing_agent.core.errors import AppError, ErrCheckpointConflict
from testing_agent.core.utc import as_utc
from testing_agent.core.worker_protocol import (
    CHECKPOINT_CAPABILITY,
    LEASE_PROOF_CAPABILITY,
    WorkerProtocolSettings,
)
from testing_agent.db.session import get_session
from testing_agent.domain.checkpoint_receipt import (
    CHECKPOINT_RECEIPT_KEY,
    CheckpointReceiptSigner,
    checkpoint_digest,
)
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.ai_generation_stage import AiGenerationStage
from testing_agent.models.integration_connection import IntegrationConnection
from testing_agent.models.project import Project
from testing_agent.models.user import User
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.ui_test_case_run import UiTestCaseRunRepository
from testing_agent.repositories.worker_task import WorkerTaskRepository
from testing_agent.schemas.api_run import RunApiCaseRequest
from testing_agent.schemas.ui_run import DebugRunUiCaseRequest
from testing_agent.schemas.workers import (
    AiCheckpointRequest,
    WorkerClaimRequest,
    WorkerTaskEventRequest,
)
from testing_agent.services.stage_storage import DirectStageStorage
from testing_agent.services.stage_storage.worker_service import DirectStageWorkerService
from testing_agent.services.ui_test_case_run import UiTestCaseRunService
from testing_agent.services.worker import find_task
from testing_agent.services.worker_authorization import revoke_executions
from testing_agent.services.worker_domains.read_access import ReadIdentity
from testing_agent.services.worker_task import WorkerTaskService

PROTOCOL = WorkerProtocolSettings(
    advertise_v1=True,
    strict_reads=True,
    signing_kid="first",
    verification_keys={"first": bytes(range(32)).hex(), "second": bytes(range(1, 33)).hex()},
)
TASK = "active-task"
WORKER = "node"
NON_ASCII_IDS = ("é", "节点-1")


def protocol_client(sessions, protocol):
    shared = "shared-authentication-token-for-tests"
    settings = replace(
        worker_settings(), worker_protocol=protocol, worker_key=shared, integration_key=shared
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    async def session_override():
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://worker.test",
        headers={"X-Worker-Token": settings.worker_key},
    )


async def seed_pending(mysql):
    with Session(mysql, expire_on_commit=False) as db:
        db.add(User(user_id="u", nickname="owner"))
        db.add(Project(project_id="p", user_id="u", name="test"))
        db.flush()
        db.add(
            IntegrationConnection(
                connection_id="llm",
                user_id="u",
                project_id="p",
                provider="llm",
                name="llm",
                status="active",
                secret_json={"apiKey": "fixture"},
            )
        )
        ai_task = seed_task(db)
        stage = AiGenerationStage(
            id="checkpoint-stage", task_id=ai_task.task_id, stage="case_names"
        )
        db.add(stage)
        db.commit()
        attempt = await DirectStageStorage(AsyncSessionAdapter(db)).prepare(
            stage.id,
            worker_task_id=TASK,
            requested_by="u",
            input_snapshot={
                "source": TRACEABLE_SOURCE,
                "config": TRACEABLE_CONFIG,
                "llmConnectionId": "llm",
            },
        )
        db.add(
            WorkerTask(
                domain="ai",
                task_id=TASK,
                task_type="functional_case_generate",
                run_id=attempt.id,
                status="pending",
            )
        )
        db.commit()
        return stage.id


async def seed_running(mysql, sessions):
    stage_id = await seed_pending(mysql)
    async with sessions() as session:
        service = WorkerTaskService(WorkerTaskRepository(session), protocol=PROTOCOL)
        claim = await service.claim(
            "ai", WorkerClaimRequest(workerId=WORKER, capabilities=[LEASE_PROOF_CAPABILITY])
        )
        event = WorkerTaskEventRequest(workerId=WORKER, taskId=TASK, runId=claim["attemptId"])
        await service.started("ai", TASK, event)
        return stage_id, claim, event


async def test_v1_claim_worker_id_matches_read_and_checkpoint_on_mysql(mysql, sessions):
    await seed_pending(mysql)
    base = "/internal/ai-worker/tasks"
    runtime = f"{base}/{TASK}"
    checkpoint = f"{runtime}/checkpoints/case_names"
    worker_id = "A !~" + "w" * 116
    caps = [LEASE_PROOF_CAPABILITY, CHECKPOINT_CAPABILITY]
    async with protocol_client(sessions, PROTOCOL) as client:
        for invalid in ("worker,other", "w" * 121, *NON_ASCII_IDS):
            rejected = await client.post(
                f"{base}/claim", json={"workerId": invalid, "capabilities": caps}
            )
            assert rejected.status_code == 400
            async with sessions() as session:
                pending = await find_task(session, "ai", TASK)
                assert pending.status == "pending" and pending.worker_id == ""
                assert pending.lease_expires_at is None
        response = await client.post(
            f"{base}/claim", json={"workerId": worker_id, "capabilities": caps}
        )
        assert response.status_code == 200
        claim = response.json()
        identity = {"workerId": worker_id, "taskId": TASK, "attemptId": claim["attemptId"]}
        assert claim["checkpointDeliveryVersion"] == 1
        headers = {"X-Worker-Id": worker_id, "X-Attempt-Id": claim["attemptId"]}
        assert (
            await client.get(
                f"{runtime}/snapshot",
                headers={**headers, "X-Worker-Lease-Proof": claim["leaseProof"]},
            )
        ).status_code == 200
        assert (await client.post(f"{runtime}/started", json=identity)).status_code == 204
        config = {**TRACEABLE_CONFIG, "caseNames": TRACEABLE_POINTS}
        submission = {**identity, "configJson": config}
        for invalid in ("worker,other", *NON_ASCII_IDS):
            rejected = await client.post(checkpoint, json={**submission, "workerId": invalid})
            assert rejected.status_code == 400
        ack = await client.post(checkpoint, json=submission)
        assert ack.status_code == 200
        receipt_headers = {**headers, "X-Checkpoint-Digest": checkpoint_digest(config, None)}
        for invalid in ("worker,other", b"\xe9", "节点-1".encode()):
            rejected = await client.get(
                checkpoint, headers={**receipt_headers, "X-Worker-Id": invalid}
            )
            assert rejected.status_code == 400
        replayed = await client.get(checkpoint, headers=receipt_headers)
        assert replayed.status_code == 200 and replayed.json() == {**ack.json(), "replayed": True}


@pytest.mark.parametrize(
    ("domain", "unified"), [("api", False), ("ui", False), ("api", True), ("ui", True)]
)
async def test_v1_execution_claim_rejects_unicode_without_occupying_mysql_queue(
    mysql, sessions, domain, unified
):
    with Session(mysql, expire_on_commit=False) as db:
        seed(db)
        if domain == "api":
            cases, _ = services(db)
            await cases.run("u1", "api-case", RunApiCaseRequest(environmentId="env"))
        else:
            ui = UiTestCaseRunService(UiTestCaseRunRepository(AsyncSessionAdapter(db)))
            await ui.debug_run_case("u1", "case", DebugRunUiCaseRequest(environmentId="ui-env"))
        queue = db.scalar(select(WorkerTask).where(WorkerTask.domain == domain))
        task_id = queue.task_id
        unclaimed = queue.status, queue.worker_id, queue.lease_expires_at

    prefix = f"/internal/{domain}-worker/tasks"
    path = "/internal/api-worker/tasks/claim-next" if unified else f"{prefix}/claim"
    worker_id = "A !~" + "w" * 116
    async with protocol_client(sessions, PROTOCOL) as client:
        for invalid in NON_ASCII_IDS:
            rejected = await client.post(
                path, json={"workerId": invalid, "capabilities": [LEASE_PROOF_CAPABILITY]}
            )
            assert rejected.status_code == 400
            async with sessions() as session:
                queue = await find_task(session, domain, task_id)
                assert (queue.status, queue.worker_id, queue.lease_expires_at) == unclaimed

        response = await client.post(
            path, json={"workerId": worker_id, "capabilities": [LEASE_PROOF_CAPABILITY]}
        )
        assert response.status_code == 200
        claim = response.json()
        if domain == "api" or unified:
            claim = claim["data"]
        assert claim["taskId"] == task_id and claim["domain"] == domain
        runtime = f"{prefix}/{task_id}"
        headers = {
            "X-Worker-Id": worker_id,
            "X-Run-Id": claim["runId"],
            "X-Worker-Lease-Proof": claim["leaseProof"],
        }
        assert (await client.get(f"{runtime}/snapshot", headers=headers)).status_code == 200


async def test_negotiated_heartbeat_waiting_on_stage_does_not_revive_expired_queue(mysql, sessions):
    stage_id, _, event = await seed_running(mysql, sessions)
    deadline = datetime.now(UTC).replace(microsecond=0) + timedelta(seconds=3)
    async with sessions() as prepare:
        task = await find_task(prepare, "ai", TASK)
        task.lease_expires_at = deadline
        await prepare.commit()
    async with sessions() as blocker, sessions() as monitor, sessions() as worker:
        blocking_id = await blocker.scalar(text("SELECT CONNECTION_ID()"))
        await DirectStageStorage(blocker).lock_stage(stage_id)
        result = asyncio.create_task(
            WorkerTaskService(WorkerTaskRepository(worker)).heartbeat(
                "ai",
                TASK,
                event,
            )
        )
        try:
            await wait_for_lock_wait(monitor, blocked_by=blocking_id)
            await asyncio.sleep(max(0, (deadline - datetime.now(UTC)).total_seconds()) + 0.05)
        finally:
            await blocker.rollback()
        with pytest.raises(AppError) as error:
            await asyncio.wait_for(result, timeout=5)
        assert error.value.http_code == 409
        await worker.rollback()
        persisted = await find_task(worker, "ai", TASK)
        assert as_utc(persisted.lease_expires_at) == deadline
        assert persisted.status == "running"


@pytest.mark.parametrize("revoke", [True, False], ids=["revocation", "expiry"])
async def test_strict_read_waits_for_queue_retirement(mysql, sessions, revoke):
    _, claim, _ = await seed_running(mysql, sessions)
    identity = ReadIdentity(WORKER, claim["attemptId"], claim["leaseProof"])
    async with sessions() as blocker, sessions() as monitor, sessions() as worker:
        blocking_id = await blocker.scalar(text("SELECT CONNECTION_ID()"))
        held = await find_task(blocker, "ai", TASK)
        service = WorkerTaskService(WorkerTaskRepository(worker), protocol=PROTOCOL)
        result = asyncio.create_task(service.llm_credentials(TASK, identity))
        try:
            await wait_for_lock_wait(monitor, blocked_by=blocking_id)
            if revoke:
                await revoke_executions(blocker, actor="u", connection_id="llm")
            else:
                held.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
                await DirectStageWorkerService(blocker).expire(held)
            await blocker.commit()
        finally:
            await blocker.rollback()
        with pytest.raises(AppError) as error:
            await asyncio.wait_for(result, timeout=5)
        assert error.value.http_code == 409
        await worker.rollback()
        persisted = await find_task(worker, "ai", TASK)
        assert persisted.status == "failed" and persisted.finished_at is not None


async def test_concurrent_checkpoint_payloads_are_applied_once(mysql, sessions):
    _, claim, _ = await seed_running(mysql, sessions)
    body = AiCheckpointRequest(
        workerId=WORKER,
        taskId=TASK,
        attemptId=claim["attemptId"],
        configJson={**TRACEABLE_CONFIG, "caseNames": TRACEABLE_POINTS},
    )

    async def submit(request):
        async with sessions() as session:
            try:
                return await WorkerTaskService(
                    WorkerTaskRepository(session), protocol=PROTOCOL
                ).submit_checkpoint(
                    TASK,
                    "case_names",
                    request,
                )
            except AppError as error:
                return error.code

    first, second, third = await asyncio.gather(
        submit(body),
        submit(body),
        submit(body.model_copy(update={"result_summary_json": {"x": 1}})),
    )
    results = (first, second, third)
    accepted = [item for item in results if not isinstance(item, int)]
    assert sum(not item.replayed for item in accepted) == 1
    assert ErrCheckpointConflict.code in results
    if len(accepted) == 2:
        assert accepted[0].payload_digest == accepted[1].payload_digest
    async with sessions() as session:
        row = await session.scalar(
            select(AiGenerationAttempt).where(AiGenerationAttempt.id == claim["attemptId"])
        )
        queue = await find_task(session, "ai", TASK)
        assert queue.status == row.status == "success"
        assert as_utc(queue.finished_at) == as_utc(queue.lease_expires_at)


@pytest.mark.parametrize("method", ["POST", "PATCH"])
async def test_checkpoint_waiting_on_stage_rechecks_original_lease(mysql, sessions, method):
    stage_id, claim, _ = await seed_running(mysql, sessions)
    config = {**TRACEABLE_CONFIG, "caseNames": TRACEABLE_POINTS}
    body = {
        "workerId": WORKER,
        "taskId": TASK,
        "attemptId": claim["attemptId"],
        "configJson": config,
    }

    deadline = datetime.now(UTC).replace(microsecond=0) + timedelta(seconds=4)
    async with sessions() as setup:
        task = await find_task(setup, "ai", TASK)
        task.lease_expires_at = deadline
        await setup.commit()

    base = f"/internal/ai-worker/tasks/{TASK}"
    checkpoint = f"{base}/checkpoints/case_names"
    path = checkpoint
    if method == "PATCH":
        body.update(currentStage="case_names", stageStatus="waiting_review")
        path = f"{base}/progress"
    async with (
        protocol_client(sessions, PROTOCOL) as client,
        sessions() as blocker,
        sessions() as monitor,
    ):
        blocking_id = await blocker.scalar(text("SELECT CONNECTION_ID()"))
        await DirectStageStorage(blocker).lock_stage(stage_id)
        waiting = asyncio.create_task(client.request(method, path, json=body))
        try:
            await wait_for_lock_wait(monitor, blocked_by=blocking_id)
            await asyncio.sleep(max(0, (deadline - datetime.now(UTC)).total_seconds()) + 0.05)
        finally:
            await blocker.rollback()
        response = await asyncio.wait_for(waiting, timeout=5)
        assert response.status_code == 409
        receipt = await client.get(
            checkpoint,
            headers={
                "X-Worker-Id": WORKER,
                "X-Attempt-Id": claim["attemptId"],
                "X-Checkpoint-Digest": checkpoint_digest(config, None),
            },
        )
        assert receipt.status_code == 404

    async with sessions() as check:
        task = await find_task(check, "ai", TASK)
        attempt = await check.get(AiGenerationAttempt, claim["attemptId"])
        stage = await check.get(AiGenerationStage, stage_id)
        assert task.status == attempt.status == "running"
        assert as_utc(task.lease_expires_at) == deadline
        assert CHECKPOINT_RECEIPT_KEY not in (attempt.output_context_json or {})
        assert stage.active_attempt_id == claim["attemptId"] and stage.current_attempt_id is None


async def test_persisted_checkpoint_receipt_survives_replica_rotation_and_is_attempt_bound(
    mysql, sessions
):
    _, claim, _ = await seed_running(mysql, sessions)
    config = {**TRACEABLE_CONFIG, "caseNames": TRACEABLE_POINTS}
    stage = "case_names"
    attempt_id = claim["attemptId"]
    digest = checkpoint_digest(config, None)
    path = f"/internal/ai-worker/tasks/{TASK}/checkpoints/{stage}"
    body = {
        "worker_id": WORKER,
        "task_id": TASK,
        "attempt_id": attempt_id,
        "config_json": config,
    }
    headers = {
        "X-Worker-Id": WORKER,
        "X-Attempt-Id": attempt_id,
        "X-Checkpoint-Digest": digest,
    }
    async with protocol_client(sessions, PROTOCOL) as original:
        assert (await original.post(path, json={**body, "taskId": TASK})).status_code == 400
        first = await original.post(path, json=body)
        assert first.status_code == 200 and first.json()["replayed"] is False
        assert first.json()["payloadDigest"] == digest

    rotated = replace(PROTOCOL, signing_kid="second")
    rollback = replace(rotated, signing_kid="", advertise_v1=False, strict_reads=False)
    for replica in (rotated, rollback):
        async with protocol_client(sessions, replica) as client:
            queried = await client.get(path, headers=headers)
            assert queried.status_code == 200
            assert queried.json() == {**first.json(), "replayed": True}
            replay = await client.post(path, json=body)
            assert replay.status_code == 200 and replay.json() == queried.json()

    retired = replace(rotated, verification_keys={"second": PROTOCOL.verification_keys["second"]})
    async with protocol_client(sessions, retired) as client:
        assert (await client.get(path, headers=headers)).status_code == 404

    signer = CheckpointReceiptSigner(PROTOCOL.signing_kid, PROTOCOL.verification_keys)
    wrong_attempt = signer.seal((TASK, "a-different-attempt", stage, WORKER), digest)
    assert wrong_attempt is not None
    async with sessions() as session:
        attempt = await session.get(AiGenerationAttempt, attempt_id)
        assert attempt.output_context_json[CHECKPOINT_RECEIPT_KEY]["kid"] == "first"
        attempt.output_context_json = {
            **attempt.output_context_json,
            CHECKPOINT_RECEIPT_KEY: wrong_attempt,
        }
        await session.commit()

    async with protocol_client(sessions, rotated) as client:
        assert (await client.get(path, headers=headers)).status_code == 404
        replay = await client.post(path, json=body)
        assert replay.status_code == 409 and replay.json()["code"] == 409


async def test_connection_revocation_locks_only_dependent_ai_task(mysql, sessions):
    await seed_running(mysql, sessions)
    query = (
        select(WorkerTask.status)
        .where(WorkerTask.domain == "ai", WorkerTask.task_id == TASK)
        .with_for_update(skip_locked=True)
    )
    async with sessions() as revoker, sessions() as other:
        await revoke_executions(revoker, actor="u", connection_id="unrelated")
        assert await other.scalar(query) == "running"
        await other.rollback()
        await revoke_executions(revoker, actor="u", connection_id="llm")
        assert await other.scalar(query) is None
        await revoker.commit()
        assert await other.scalar(query) == "failed"
