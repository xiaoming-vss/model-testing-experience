"""Producer-side contract for negotiated Worker reads, checkpoints and heartbeat ACKs."""

import hashlib
import hmac
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from support.ai_execution import AsyncSessionAdapter
from support.ai_execution import db as db
from support.api_run_scope import seed, services
from support.direct_stage_storage import (
    TRACEABLE_CONFIG,
    TRACEABLE_POINTS,
    TRACEABLE_SOURCE,
    setup_stage,
)
from support.worker_contract import worker_settings

from testing_agent.api.deps import get_file_service, get_worker_task_service
from testing_agent.app import create_app
from testing_agent.core.config import get_settings, load_settings
from testing_agent.core.errors import AppError, ErrCheckpointConflict, ErrWorkerLeaseLost
from testing_agent.core.utc import as_utc
from testing_agent.core.worker_protocol import (
    CHECKPOINT_CAPABILITY,
    HEARTBEAT_ACK_CAPABILITY,
    LEASE_PROOF_CAPABILITY,
    WorkerProtocolSettings,
)
from testing_agent.domain.checkpoint_receipt import (
    CHECKPOINT_RECEIPT_KEY,
    checkpoint_digest,
)
from testing_agent.domain.generation_root_fingerprints import fingerprint_generation_basis
from testing_agent.domain.generation_source_closure import RootSnapshot
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.generation_candidates import (
    AiGenerationCandidate,
    RequirementGenerationChain,
)
from testing_agent.models.integration_connection import IntegrationConnection
from testing_agent.models.requirement import Requirement
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.ui_test_case_run import UiTestCaseRunRepository
from testing_agent.repositories.worker_task import WorkerTaskRepository
from testing_agent.schemas.api_run import RunApiCaseRequest, RunApiCollectionRequest
from testing_agent.schemas.ui_run import DebugRunUiCaseRequest, RunUiSuiteRequest
from testing_agent.services.integration_credentials import IntegrationCredentialCipher
from testing_agent.services.stage_storage import worker_events
from testing_agent.services.stage_storage.run_view import direct_attempt_view
from testing_agent.services.ui_test_case_run import UiTestCaseRunService
from testing_agent.services.worker_domains.read_access import ensure_read_lease
from testing_agent.services.worker_task import WorkerTaskService

AI = "/internal/ai-worker/tasks"
WORKER = "node"
KEYS = {"first": bytes(range(32)).hex(), "second": bytes(range(1, 33)).hex()}
ADVERTISE = WorkerProtocolSettings(advertise_v1=True, signing_kid="first", verification_keys=KEYS)
STRICT = replace(ADVERTISE, strict_reads=True, strict_checkpoints=True)
NON_ASCII_IDS = ("é", "节点-1")
NON_ASCII_HEADER_VALUES = (b"\xe9", "节点-1".encode())


def client_for(db, protocol, *, files=None, cipher=None, settings=None):
    settings = replace(settings or worker_settings(), worker_protocol=protocol)
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    async def worker():
        try:
            yield WorkerTaskService(
                WorkerTaskRepository(AsyncSessionAdapter(db)),
                protocol=protocol,
                credential_cipher=cipher,
            )
        finally:
            db.rollback()

    app.dependency_overrides[get_worker_task_service] = worker
    if files is not None:
        app.dependency_overrides[get_file_service] = lambda: files
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://worker.test",
        headers={"X-Worker-Token": settings.worker_key},
    )


async def seed_ai(db):
    stage, storage = setup_stage(db)
    db.add(
        RequirementGenerationChain(
            chain_id="chain",
            requirement_id="r",
            kind="function",
            task_id=stage.task_id,
        )
    )
    db.commit()
    snapshot = {
        "source": TRACEABLE_SOURCE,
        "config": TRACEABLE_CONFIG,
        "llmConnectionId": "llm",
        "candidateProtocol": "single-current/1",
        "candidateInput": {
            "generationMode": "current",
            "lineageHash": "lineage",
            "rootSources": [
                {
                    "snapshotId": "root",
                    "resourceKind": "requirement",
                    "resourceId": "r",
                    "contentHash": "h" * 64,
                },
            ],
        },
    }
    snapshot["candidateBasisHash"] = fingerprint_generation_basis(
        kind="function",
        stage=stage.stage,
        input_snapshot=snapshot,
        roots=(RootSnapshot("root", "requirement", "r", "h" * 64),),
        lineage_hash="lineage",
        attachment_hashes={},
    )
    attempt = await storage.prepare(
        stage.id,
        worker_task_id="ai-task",
        requested_by="u",
        input_snapshot=snapshot,
    )
    queue = WorkerTask(
        domain="ai",
        task_id="ai-task",
        task_type="functional_case_generate",
        run_id=attempt.id,
        status="pending",
    )
    db.add(queue)
    db.commit()
    return stage, attempt, queue


async def claim_ai(client, capabilities=None):
    response = await client.post(
        f"{AI}/claim",
        json={
            "workerId": WORKER,
            "capabilities": capabilities
            if capabilities is not None
            else [
                LEASE_PROOF_CAPABILITY,
                CHECKPOINT_CAPABILITY,
                HEARTBEAT_ACK_CAPABILITY,
            ],
        },
    )
    assert response.status_code == 200
    return response.json()


def ai_headers(claim):
    return {
        "X-Worker-Id": WORKER,
        "X-Attempt-Id": claim["attemptId"],
        "X-Worker-Lease-Proof": claim["leaseProof"],
    }


@pytest.mark.parametrize("advertise", [False, True])
async def test_ai_claim_and_compatibility_metrics(db, caplog, advertise):
    await seed_ai(db)
    caplog.set_level("INFO")
    protocol = ADVERTISE if advertise else WorkerProtocolSettings()
    async with client_for(db, protocol) as client:
        # A version-aware claim receives capabilities only after the fleet gate opens.
        claim = await claim_ai(client)
        assert ("leaseProof" in claim) is advertise
        assert claim.get("checkpointDeliveryVersion") == (1 if advertise else None)
        assert claim.get("heartbeatAckVersion") == (1 if advertise else None)
        path = f"{AI}/ai-task/snapshot"
        assert (await client.get(path)).status_code == 200
        identity = {"workerId": WORKER, "attemptId": claim["attemptId"]}
        assert (await client.get(path, params=identity)).status_code == 200
        assert (await client.get(path, params={**identity, "workerId": "other"})).status_code == 403
    assert '"metric":"worker_legacy_read_total"' in caplog.text
    assert '"reason":"identity_missing"' in caplog.text
    assert '"reason":"proof_missing"' in caplog.text


@pytest.mark.parametrize(
    ("protocol", "capabilities"),
    [
        (ADVERTISE, [LEASE_PROOF_CAPABILITY]),
        (ADVERTISE, [CHECKPOINT_CAPABILITY]),
        (ADVERTISE, [HEARTBEAT_ACK_CAPABILITY]),
        (replace(ADVERTISE, strict_reads=True), []),
        (replace(ADVERTISE, strict_checkpoints=True), []),
    ],
)
async def test_ai_v1_claim_rejects_unusable_worker_ids_before_claiming(db, protocol, capabilities):
    _, attempt, queue = await seed_ai(db)
    async with client_for(db, protocol) as client:
        for invalid in ("node,other", " node", "node ", "node\x7f", "w" * 121, *NON_ASCII_IDS):
            response = await client.post(
                f"{AI}/claim", json={"workerId": invalid, "capabilities": capabilities}
            )
            assert response.status_code == 400
            assert queue.status == "pending"
            assert queue.worker_id == "" and queue.lease_expires_at is None
            assert attempt.status == "pending"


@pytest.mark.parametrize(
    ("protocol", "capabilities"),
    [(WorkerProtocolSettings(), [LEASE_PROOF_CAPABILITY, CHECKPOINT_CAPABILITY]), (ADVERTISE, [])],
)
@pytest.mark.parametrize("worker_id", ["node,legacy", *NON_ASCII_IDS])
async def test_legacy_ai_claim_preserves_ids_without_a_v1_protocol(
    db, protocol, capabilities, worker_id
):
    _, _, queue = await seed_ai(db)
    async with client_for(db, protocol) as client:
        response = await client.post(
            f"{AI}/claim", json={"workerId": worker_id, "capabilities": capabilities}
        )
        assert response.status_code == 200
        claim = response.json()
        assert queue.status == "claimed" and queue.worker_id == worker_id
        assert "leaseProof" not in claim and "checkpointDeliveryVersion" not in claim
        path = f"{AI}/{claim['taskId']}"
        assert (await client.get(f"{path}/snapshot")).status_code == 200
        body = {**checkpoint_payload(claim), "workerId": worker_id}
        assert (
            await client.post(f"{path}/started", json=payload_identity(body))
        ).status_code == 204
        assert (
            await client.patch(
                f"{path}/progress",
                json={**body, "currentStage": "case_names", "stageStatus": "waiting_review"},
            )
        ).status_code == 204


async def test_strict_read_identity_errors_and_key_rotation(db):
    stage, _, queue = await seed_ai(db)
    async with client_for(db, STRICT) as issuer:
        claim = await claim_ai(issuer)
    identity = ai_headers(claim)
    path = f"{AI}/ai-task/snapshot"
    rotated = replace(STRICT, signing_kid="second")
    async with client_for(db, rotated) as client:
        good = await client.get(path, headers=identity)
        assert good.status_code == 200
        assert "leaseProof" not in good.json()
        assert good.headers["cache-control"] == "no-store"
        aliases = {"workerId": WORKER, "attemptId": claim["attemptId"]}
        bad_headers = [
            ({}, {}, 400),
            ({"X-Worker-Id": WORKER}, {}, 400),
            ({"X-Worker-Lease-Proof": claim["leaseProof"]}, {}, 400),
            (identity, {"runId": claim["attemptId"]}, 400),
            (identity, {"workerId": "different"}, 400),
            (identity, {"leaseProof": "ignored"}, 400),
            (identity, [("workerId", WORKER), ("workerId", WORKER)], 400),
            ({**identity, "X-Run-Id": claim["attemptId"]}, {}, 400),
            ({**identity, "X-Worker-Id": " "}, {}, 400),
            ({**identity, "X-Worker-Id": f"{WORKER},{WORKER}"}, {}, 400),
            ({**identity, "X-Worker-Id": "a" * 121}, {}, 400),
            ({**identity, "X-Worker-Token": "wrong"}, {}, 401),
            ({**identity, "X-Worker-Id": "other"}, {}, 403),
            ({**identity, "X-Worker-Lease-Proof": "wrong"}, {}, 403),
            ({**identity, "X-Attempt-Id": "obsolete"}, {}, 409),
            ({"X-Worker-Lease-Proof": claim["leaseProof"]}, aliases, 200),
            (identity, aliases, 200),
        ]
        for headers, query, status in bad_headers:
            response = await client.get(path, headers=headers, params=query)
            assert response.status_code == status
            assert response.headers["cache-control"] == "no-store"
        for invalid in NON_ASCII_HEADER_VALUES:
            for name in ("X-Worker-Id", "X-Attempt-Id"):
                assert (
                    await client.get(path, headers={**identity, name: invalid})
                ).status_code == 400
        for invalid in NON_ASCII_IDS:
            for name in ("workerId", "attemptId"):
                assert (
                    await client.get(
                        path,
                        headers={"X-Worker-Lease-Proof": claim["leaseProof"]},
                        params={**aliases, name: invalid},
                    )
                ).status_code == 400
        duplicate = await client.get(path, headers=[*identity.items(), ("X-Worker-Id", WORKER)])
        assert duplicate.status_code == 400
        for suffix in (
            "llm-credentials",
            "gitlab-credentials",
            "ui-surface-browser",
            "requirement-document",
        ):
            assert (await client.get(f"{AI}/ai-task/{suffix}")).status_code == 400
        credentials = await client.get(f"{AI}/ai-task/llm-credentials", headers=identity)
        assert credentials.status_code == 200
        assert credentials.headers["cache-control"] == "no-store"
        for status, deadline in (
            ("claimed", None),
            ("claimed", datetime.now(UTC) - timedelta(seconds=1)),
            ("stopping", datetime.now(UTC) + timedelta(minutes=1)),
            ("success", datetime.now(UTC) + timedelta(minutes=1)),
        ):
            queue.status, queue.lease_expires_at = status, deadline
            db.commit()
            assert (await client.get(path, headers=identity)).status_code == 409
        queue.status = "claimed"
        stage.active_attempt_id = None
        db.commit()
        retired = await client.get(path, headers=identity)
        assert retired.status_code == 410
        assert retired.json()["code"] == 410
        assert queue.status == "claimed"
    async with client_for(db, ADVERTISE) as compatible:
        assert (await compatible.get(path)).status_code == 403
        assert (await compatible.get(path, params=aliases)).status_code == 410
        for suffix in ("llm-credentials", "ui-surface-browser", "requirement-document"):
            route = f"{AI}/ai-task/{suffix}"
            assert (await compatible.get(route)).status_code == 403
            assert (await compatible.get(route, params=aliases)).status_code == 410
    async with client_for(
        db, replace(rotated, verification_keys={"second": KEYS["second"]})
    ) as client:
        assert (await client.get(path, headers=identity)).status_code == 403


async def test_ai_read_authorization_rejection_does_not_retire_task(db):
    _, attempt, queue = await seed_ai(db)
    async with client_for(db, STRICT) as client:
        identity = ai_headers(await claim_ai(client))
        connection = db.scalar(
            select(IntegrationConnection).where(IntegrationConnection.connection_id == "llm")
        )
        connection.status = "disabled"
        db.commit()
        response = await client.get(f"{AI}/ai-task/snapshot", headers=identity)
        assert response.status_code == 403
        assert queue.status == attempt.status == "claimed"


async def test_ui_generation_credentials_and_document_bind_to_the_ai_lease(db):
    stage, storage = setup_stage(db)
    stage.stage = "ui_yaml"
    task = db.scalar(select(AiGenerateTask).where(AiGenerateTask.task_id == stage.task_id))
    task.task_type = "ui_case_generate"
    requirement = db.scalar(select(Requirement))
    requirement.document_file_id, requirement.document_hash = "document", "hash"
    cipher = IntegrationCredentialCipher("k" * 32)
    db.add(
        IntegrationConnection(
            connection_id="gitlab",
            user_id="u",
            project_id="p",
            provider="gitlab",
            name="gitlab",
            status="active",
            base_url="https://git.example",
            access_token=cipher.encrypt("fixture-token"),
        )
    )
    db.commit()
    attempt = await storage.prepare(
        stage.id,
        worker_task_id="ui-ai-task",
        requested_by="u",
        input_snapshot={
            "llmConnectionId": "llm",
            "config": {},
            "source": {
                "uiWorkflowVersion": "ui_recorded/1.0",
                "hasLoginNote": True,
                "documentFileId": "document",
                "documentHash": "hash",
                "bindings": [
                    {
                        "connectionId": "gitlab",
                        "instanceUrl": "https://git.example",
                        "repositoryId": "repository",
                    }
                ],
            },
        },
    )
    attempt.ui_browser_credentials = cipher.encrypt(json.dumps({"baseUrl": "https://ui.example"}))
    queue = WorkerTask(
        domain="ai",
        task_id="ui-ai-task",
        task_type="ui_case_generate",
        run_id=attempt.id,
        status="pending",
    )
    db.add(queue)
    db.commit()
    document = SimpleNamespace(
        project_id="p",
        resource_type="requirement",
        resource_id="r",
        purpose="requirement",
        status="attached",
        sha256="hash",
    )
    files = SimpleNamespace(
        get=AsyncMock(return_value=document),
        ticket=AsyncMock(return_value={"url": "fixture-url"}),
    )
    async with client_for(db, STRICT, files=files, cipher=cipher) as client:
        identity = ai_headers(await claim_ai(client))
        base = f"{AI}/ui-ai-task"
        for suffix in ("gitlab-credentials", "ui-surface-browser", "requirement-document"):
            path = f"{base}/{suffix}"
            response = await client.get(path, headers=identity)
            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-store"
            bad = await client.get(path, headers={**identity, "X-Worker-Lease-Proof": "invalid"})
            assert bad.status_code == 403
        files.ticket.assert_awaited_once()
        document.resource_id = "different-requirement"
        assert (
            await client.get(f"{base}/requirement-document", headers=identity)
        ).status_code == 404
        requirement.document_hash = "changed"
        db.commit()
        assert (
            await client.get(f"{base}/requirement-document", headers=identity)
        ).status_code == 409
        files.ticket.assert_awaited_once()


async def seed_execution_claim(db, domain, group):
    seed(db)
    if domain == "api":
        cases, collections = services(db)
        if group:
            await collections.run("u1", "collection", RunApiCollectionRequest(environmentId="env"))
        else:
            await cases.run("u1", "api-case", RunApiCaseRequest(environmentId="env"))
    else:
        ui = UiTestCaseRunService(UiTestCaseRunRepository(AsyncSessionAdapter(db)))
        if group:
            await ui.run_suite("u1", "suite", RunUiSuiteRequest(environmentId="ui-env"))
        else:
            await ui.debug_run_case("u1", "case", DebugRunUiCaseRequest(environmentId="ui-env"))


@pytest.mark.parametrize(
    ("domain", "group", "unified"),
    [
        ("api", False, False),
        ("api", True, True),
        ("ui", False, True),
        ("ui", True, False),
    ],
)
async def test_execution_claims_serialize_proofs_for_parent_runtime_ids(db, domain, group, unified):
    await seed_execution_claim(db, domain, group)
    prefix = f"/internal/{domain}-worker/tasks"
    claim_path = "/internal/api-worker/tasks/claim-next" if unified else f"{prefix}/claim"
    queue = db.scalar(select(WorkerTask).where(WorkerTask.domain == domain))
    before = queue.status, queue.worker_id, queue.lease_expires_at
    worker_id = "A !~" + "w" * 116
    async with client_for(db, STRICT) as client:
        for invalid in ("node,other", "w" * 121, *NON_ASCII_IDS):
            rejected = await client.post(
                claim_path,
                json={"workerId": invalid, "capabilities": [LEASE_PROOF_CAPABILITY]},
            )
            assert rejected.status_code == 400
            assert (queue.status, queue.worker_id, queue.lease_expires_at) == before
        response = await client.post(
            claim_path,
            json={"workerId": worker_id, "capabilities": [LEASE_PROOF_CAPABILITY]},
        )
        assert response.status_code == 200
        claim = response.json()
        if domain == "api" or unified:
            claim = claim["data"]
        assert claim["domain"] == domain
        runtime = f"{prefix}/{claim['taskId']}"
        assert (
            await client.post(
                f"{runtime}/started",
                json={
                    "workerId": worker_id,
                    "runId": claim["runId"],
                },
            )
        ).status_code in {200, 204}
        identity = {
            "X-Worker-Id": worker_id,
            "X-Run-Id": claim["runId"],
            "X-Worker-Lease-Proof": claim["leaseProof"],
        }
        assert (await client.get(f"{runtime}/snapshot", headers=identity)).status_code == 200
        aliases = {"workerId": worker_id, "runId": claim["runId"]}
        proof_header = {"X-Worker-Lease-Proof": claim["leaseProof"]}
        assert (
            await client.get(f"{runtime}/snapshot", params=aliases, headers=proof_header)
        ).status_code == 200
        for invalid in NON_ASCII_IDS:
            assert (
                await client.get(
                    f"{runtime}/snapshot",
                    params={**aliases, "runId": invalid},
                    headers=proof_header,
                )
            ).status_code == 400
        assert (
            await client.get(
                f"{runtime}/snapshot",
                headers={
                    **identity,
                    "X-Run-Id": "child-or-different-run",
                },
            )
        ).status_code == 409
        assert (
            await client.get(
                f"{runtime}/snapshot",
                headers={
                    **identity,
                    "X-Attempt-Id": claim["runId"],
                },
            )
        ).status_code == 400


@pytest.mark.parametrize(
    ("domain", "unified", "protocol", "capabilities"),
    [
        ("api", False, WorkerProtocolSettings(), [LEASE_PROOF_CAPABILITY]),
        ("ui", False, ADVERTISE, [CHECKPOINT_CAPABILITY]),
        ("ui", True, ADVERTISE, []),
    ],
)
@pytest.mark.parametrize("worker_id", ["node,legacy", *NON_ASCII_IDS])
async def test_execution_claim_without_v1_preserves_legacy_worker_id(
    db, domain, unified, protocol, capabilities, worker_id
):
    await seed_execution_claim(db, domain, False)
    prefix = f"/internal/{domain}-worker/tasks"
    path = "/internal/api-worker/tasks/claim-next" if unified else f"{prefix}/claim"
    async with client_for(db, protocol) as client:
        response = await client.post(
            path, json={"workerId": worker_id, "capabilities": capabilities}
        )
        assert response.status_code == 200
        claim = response.json()
        if domain == "api" or unified:
            claim = claim["data"]
        assert "leaseProof" not in claim
        assert (await client.get(f"{prefix}/{claim['taskId']}/snapshot")).status_code == 200


def checkpoint_payload(claim):
    return {
        "workerId": WORKER,
        "taskId": claim["taskId"],
        "attemptId": claim["attemptId"],
        "configJson": {**TRACEABLE_CONFIG, "caseNames": TRACEABLE_POINTS},
    }


async def test_checkpoint_ack_replay_query_and_public_view(db, monkeypatch):
    stage, attempt, queue = await seed_ai(db)
    async with client_for(db, STRICT) as client:
        claim = await claim_ai(client)
        payload = checkpoint_payload(claim)
        path = f"{AI}/ai-task/checkpoints/case_names"
        assert (await client.post(path, json=payload)).status_code == 409
        await client.post(f"{AI}/ai-task/started", json=payload_identity(payload))
        assert (
            await client.post(
                path,
                json={
                    **payload,
                    "configJson": {**payload["configJson"], "requirementAnalysis": {}},
                },
            )
        ).status_code == 400
        for invalid in (
            json.dumps(payload).replace(
                '"configJson": {', '"configJson": {"repeat":1,"repeat":2,', 1
            ),
            json.dumps({**payload, "resultSummaryJson": {"bad": float("inf")}}),
            json.dumps({**payload, "resultSummaryJson": {CHECKPOINT_RECEIPT_KEY: "injected"}}),
            json.dumps({**payload, "worker_id": WORKER}),
            json.dumps({**payload, "task_id": "other"}),
            json.dumps({**payload, "attempt_id": attempt.id}),
            json.dumps({**payload, "config_json": payload["configJson"]}),
            json.dumps({**payload, "resultSummaryJson": None, "result_summary_json": None}),
        ):
            assert (await client.post(path, content=invalid)).status_code == 400
        for invalid in NON_ASCII_IDS:
            for name in ("workerId", "taskId", "attemptId"):
                assert (await client.post(path, json={**payload, name: invalid})).status_code == 400
        assert queue.status == attempt.status == "running"

        def expire_before_commit(_task):
            raise ErrWorkerLeaseLost()

        with monkeypatch.context() as patch:
            patch.setattr(worker_events, "ensure_read_lease", expire_before_commit)
            expired = await client.post(path, json=payload)
        assert expired.status_code == 409
        assert queue.status == attempt.status == "running"
        assert CHECKPOINT_RECEIPT_KEY not in (attempt.output_context_json or {})
        assert db.scalar(select(AiGenerationCandidate)) is None
        response = await client.post(
            path,
            json={
                "worker_id": WORKER,
                "task_id": queue.task_id,
                "attempt_id": attempt.id,
                "config_json": payload["configJson"],
                "result_summary_json": None,
            },
        )
        assert response.status_code == 200
        ack = response.json()
        assert ack == {
            "taskId": queue.task_id,
            "attemptId": attempt.id,
            "stage": "case_names",
            "accepted": True,
            "replayed": False,
            "payloadDigest": checkpoint_digest(payload["configJson"], None),
        }
        assert queue.status == attempt.status == "success"
        frozen_times = as_utc(queue.finished_at), as_utc(queue.lease_expires_at)
        original = db.scalar(select(AiGenerationCandidate))
        assert original is not None
        assert CHECKPOINT_RECEIPT_KEY not in (original.context_json or {})
        assert (
            CHECKPOINT_RECEIPT_KEY
            not in (
                await direct_attempt_view(
                    AsyncSessionAdapter(db),
                    stage.task_id,
                    attempt.id,
                )
            )["resultSummaryJson"]
        )
        db.delete(original)
        stage.active_attempt_id = "next-attempt"
        db.commit()
        replay = await client.post(path, json={**payload, "resultSummaryJson": None})
        assert replay.status_code == 200
        assert replay.json() == {**ack, "replayed": True}
        assert (as_utc(queue.finished_at), as_utc(queue.lease_expires_at)) == frozen_times
        assert db.scalar(select(AiGenerationCandidate)) is None

        headers = {
            "X-Worker-Id": WORKER,
            "X-Attempt-Id": attempt.id,
            "X-Checkpoint-Digest": ack["payloadDigest"],
        }
        async with client_for(db, replace(STRICT, signing_kid="second")) as other_replica:
            receipt = await other_replica.get(path, headers=headers)
            assert receipt.status_code == 200 and receipt.json() == replay.json()
        for invalid in NON_ASCII_HEADER_VALUES:
            for name in ("X-Worker-Id", "X-Attempt-Id"):
                assert (
                    await client.get(path, headers={**headers, name: invalid})
                ).status_code == 400
        assert (
            await client.get(path, params={"workerId": WORKER, "attemptId": attempt.id})
        ).status_code == 400
        assert (
            await client.get(path, headers={**headers, "X-Worker-Id": "other"})
        ).status_code == 403
        conflict = await client.get(path, headers={**headers, "X-Checkpoint-Digest": "a" * 64})
        assert conflict.status_code == 409 and conflict.json()["code"] == ErrCheckpointConflict.code
        conflict = await client.post(path, json={**payload, "resultSummaryJson": {"changed": True}})
        assert conflict.status_code == 409 and conflict.json()["code"] == ErrCheckpointConflict.code


def payload_identity(payload):
    return {key: payload[key] for key in ("workerId", "taskId", "attemptId")}


@pytest.mark.parametrize("strict", [False, True])
async def test_legacy_checkpoint_compatibility_and_strict_gate(db, caplog, strict):
    await seed_ai(db)
    caplog.set_level("INFO")
    async with client_for(db, STRICT if strict else ADVERTISE) as client:
        claim = await claim_ai(client, [])
        assert not (
            {"leaseProof", "checkpointDeliveryVersion", "heartbeatAckVersion"} & claim.keys()
        )
        payload = checkpoint_payload(claim)
        await client.post(f"{AI}/ai-task/started", json=payload_identity(payload))
        patch = f"{AI}/ai-task/progress"
        normal = {
            **payload_identity(payload),
            "currentStage": "case_names",
            "stageStatus": "running",
        }
        assert (await client.patch(patch, json=normal)).status_code == 204
        response = await client.patch(
            patch,
            json={
                **payload,
                "currentStage": "case_names",
                "stageStatus": "waiting_review",
            },
        )
        assert response.status_code == (409 if strict else 204)
        result = await client.post(f"{AI}/ai-task/checkpoints/case_names", json=payload)
        assert result.status_code == 200 and result.json()["replayed"] is not strict
    assert caplog.text.count('"metric":"ai_worker_legacy_checkpoint_total"') == 1


@pytest.mark.parametrize(
    "envelope", ["string", "random", "historical-mac", "historical-mac-with-kid"]
)
async def test_legacy_success_with_same_name_summary_has_no_receipt(db, envelope):
    stage, attempt, queue = await seed_ai(db)
    shared = "shared-authentication-token-for-tests"
    settings = replace(worker_settings(), worker_key=shared, integration_key=shared)
    async with client_for(db, ADVERTISE, settings=settings) as client:
        claim = await claim_ai(client)
        payload = checkpoint_payload(claim)
        digest = checkpoint_digest(payload["configJson"], None)
        if envelope == "string":
            legacy_context = digest
        elif envelope == "random":
            legacy_context = {"kid": "first", "digest": digest, "signature": "a" * 64}
        else:
            identity = (queue.task_id, attempt.id, stage.stage, WORKER)
            content = json.dumps((*identity, digest), separators=(",", ":")).encode("ascii")
            key = hmac.digest(shared.encode(), b"mtx/ai-checkpoint-receipt/v1", "sha256")
            legacy_context = {
                "digest": digest,
                "signature": hmac.new(key, content, hashlib.sha256).hexdigest(),
            }
            if envelope == "historical-mac-with-kid":
                legacy_context["kid"] = "first"
        attempt.output_context_json = {CHECKPOINT_RECEIPT_KEY: legacy_context}
        attempt.status = queue.status = "success"
        stage.active_attempt_id = None
        db.commit()
        path = f"{AI}/ai-task/checkpoints/case_names"
        assert (
            await client.get(
                path,
                headers={
                    "X-Worker-Id": WORKER,
                    "X-Attempt-Id": attempt.id,
                    "X-Checkpoint-Digest": digest,
                },
            )
        ).status_code == 404
        replay = await client.post(path, json=payload)
        assert replay.status_code == 409 and replay.json()["code"] == ErrWorkerLeaseLost.code


async def test_default_compatibility_keeps_legacy_delivery_without_a_signing_key(db):
    _, attempt, queue = await seed_ai(db)
    async with client_for(db, WorkerProtocolSettings()) as client:
        claim = await claim_ai(client)
        assert "checkpointDeliveryVersion" not in claim
        payload = checkpoint_payload(claim)
        await client.post(f"{AI}/ai-task/started", json=payload_identity(payload))
        checkpoint = f"{AI}/ai-task/checkpoints/case_names"
        assert (await client.post(checkpoint, json=payload)).status_code == 503
        assert attempt.status == queue.status == "running"
        assert db.scalar(select(AiGenerationCandidate)) is None
        response = await client.patch(
            f"{AI}/ai-task/progress",
            json={**payload, "currentStage": "case_names", "stageStatus": "waiting_review"},
        )
        assert response.status_code == 204
        assert attempt.status == queue.status == "success"
        assert CHECKPOINT_RECEIPT_KEY not in (attempt.output_context_json or {})
        headers = {
            "X-Worker-Id": WORKER,
            "X-Attempt-Id": attempt.id,
            "X-Checkpoint-Digest": checkpoint_digest(payload["configJson"], None),
        }
        assert (await client.get(checkpoint, headers=headers)).status_code == 404
        replay = await client.post(checkpoint, json=payload)
        assert replay.status_code == 409 and replay.json()["code"] == ErrWorkerLeaseLost.code


@pytest.mark.parametrize(
    "duplicate_at",
    ["body", "object", "config-text", "summary-text", "double-encoded-config"],
)
async def test_legacy_patch_accepts_duplicate_keys_without_receipt(db, duplicate_at):
    _, attempt, queue = await seed_ai(db)
    async with client_for(db, ADVERTISE) as client:
        claim = await claim_ai(client, [])
        payload = checkpoint_payload(claim)
        await client.post(f"{AI}/ai-task/started", json=payload_identity(payload))
        config = payload["configJson"]
        normalized_summary = {"count": 2} if duplicate_at == "summary-text" else None
        patch = {**payload, "currentStage": "case_names", "stageStatus": "waiting_review"}
        if duplicate_at == "body":
            wire = '{"workerId":"other",' + json.dumps(patch)[1:]
        elif duplicate_at == "object":
            wire = json.dumps(patch).replace('"configJson": {', '"configJson": {"caseNames":0,', 1)
        elif duplicate_at == "summary-text":
            patch["result_summary_json"] = '{"count":1,"count":2}'
            wire = json.dumps(patch)
        else:
            config_text = '{"caseNames":0,' + json.dumps(config)[1:]
            patch.pop("configJson")
            patch["config_json"] = (
                json.dumps(config_text) if duplicate_at == "double-encoded-config" else config_text
            )
            wire = json.dumps(patch)
        progress = await client.patch(
            f"{AI}/ai-task/progress", content=wire, headers={"Content-Type": "application/json"}
        )
        assert progress.status_code == 204
        assert attempt.status == queue.status == "success"
        assert CHECKPOINT_RECEIPT_KEY not in (attempt.output_context_json or {})
        path = f"{AI}/ai-task/checkpoints/case_names"
        headers = {
            "X-Worker-Id": WORKER,
            "X-Attempt-Id": attempt.id,
            "X-Checkpoint-Digest": checkpoint_digest(config, normalized_summary),
        }
        assert (await client.get(path, headers=headers)).status_code == 404
        replay = await client.post(path, json={**payload, "resultSummaryJson": normalized_summary})
        assert replay.status_code == 409 and replay.json()["code"] == ErrWorkerLeaseLost.code


async def test_legacy_patch_rechecks_lease_after_building_the_candidate(db, monkeypatch):
    _, attempt, queue = await seed_ai(db)
    async with client_for(db, ADVERTISE) as client:
        payload = checkpoint_payload(await claim_ai(client, []))
        await client.post(f"{AI}/ai-task/started", json=payload_identity(payload))

        def expire_before_commit(_task):
            raise ErrWorkerLeaseLost()

        monkeypatch.setattr(worker_events, "ensure_read_lease", expire_before_commit)
        rejected = await client.patch(
            f"{AI}/ai-task/progress",
            json={**payload, "currentStage": "case_names", "stageStatus": "waiting_review"},
        )
        assert rejected.status_code == 409
        assert queue.status == attempt.status == "running"
        assert CHECKPOINT_RECEIPT_KEY not in (attempt.output_context_json or {})
        assert db.scalar(select(AiGenerationCandidate)) is None


async def test_heartbeat_ack_openapi_and_legacy_semantics(db):
    _, _, queue = await seed_ai(db)
    async with client_for(db, ADVERTISE) as client:
        claim = await claim_ai(client)
        heartbeat = f"{AI}/ai-task/heartbeat"
        payload = {"workerId": WORKER, "taskId": queue.task_id, "attemptId": claim["attemptId"]}
        assert (await client.post(heartbeat, json=payload)).status_code == 204
        headers = {"X-AI-Heartbeat-Ack": "1"}
        response = await client.post(heartbeat, headers=headers, json=payload)
        assert response.status_code == 200
        ack = response.json()
        assert (ack["renewed"], ack["terminal"]) == (True, False)
        assert datetime.fromisoformat(ack["leaseExpiresAt"]) == queue.lease_expires_at.replace(
            tzinfo=UTC
        )
        assert (
            await client.post(heartbeat, headers=headers, json={"workerId": WORKER})
        ).status_code == 200
        for field, empty in (
            ("taskId", ""),
            ("taskId", None),
            ("attemptId", ""),
            ("attemptId", None),
        ):
            malformed = {**payload, field: empty}
            assert (await client.post(heartbeat, json=malformed)).status_code == 204
            expires = as_utc(queue.lease_expires_at)
            assert (
                await client.post(heartbeat, headers=headers, json=malformed)
            ).status_code == 400
            assert as_utc(queue.lease_expires_at) == expires
        queue.status = "failed"
        db.commit()
        expires = as_utc(queue.lease_expires_at)
        foreign = {**payload, "workerId": "echo-this-worker"}
        response = await client.post(heartbeat, headers=headers, json=foreign)
        assert response.status_code == 200
        assert response.json() == {
            "taskId": queue.task_id,
            "workerId": foreign["workerId"],
            "renewed": False,
            "terminal": True,
            "leaseExpiresAt": None,
        }
        assert as_utc(queue.lease_expires_at) == expires
        assert (await client.post(heartbeat, json=foreign)).status_code == 204
        assert (
            await client.post(heartbeat, headers=headers, json={"workerId": WORKER})
        ).status_code == 200
        for field, empty in (
            ("taskId", ""),
            ("taskId", None),
            ("attemptId", ""),
            ("attemptId", None),
        ):
            malformed = {**foreign, field: empty}
            assert (
                await client.post(heartbeat, headers=headers, json=malformed)
            ).status_code == 400
            assert (await client.post(heartbeat, json=malformed)).status_code == 204
        assert as_utc(queue.lease_expires_at) == expires
        wrong = await client.post(
            heartbeat, headers=headers, json={**payload, "attemptId": "wrong"}
        )
        assert wrong.status_code == 400
        schema = (await client.get("/openapi.json")).json()
        operation = schema["paths"][f"{AI}/{{taskId}}/heartbeat"]["post"]
        assert {"200", "204"} <= operation["responses"].keys()
        assert any(p["name"] == "X-AI-Heartbeat-Ack" for p in operation["parameters"])


def test_checkpoint_digest_matches_cross_worker_golden_vectors():
    path = (
        Path(__file__).resolve().parents[3]
        / "docs/control-plane/records/worker-checkpoint-digest-v1.json"
    )
    for example in json.loads(path.read_text(encoding="utf-8")):
        config = example["configJson"]
        summary = example["resultSummaryJson"]
        assert checkpoint_digest(config, summary) == example["payloadDigest"]
        assert (
            json.dumps(
                {"configJson": config, "resultSummaryJson": summary},
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            )
            == example["canonicalUtf8"]
        )


def test_configured_ring_loads_and_binds_each_claim_identity(tmp_path, monkeypatch):
    config = tmp_path / "config.toml"
    config.write_text(
        '[worker_protocol]\nadvertise_v1 = true\nstrict_reads = true\nsigning_kid = "first"\n'
    )
    monkeypatch.setenv("MTX_WORKER_LEASE_VERIFICATION_KEYS", json.dumps(KEYS))
    protocol = load_settings(config).worker_protocol
    binding = ("ai", 1, "task", "attempt", "worker")
    proof = protocol.sign(binding)
    valid = ADVERTISE.verifies(proof, binding)
    assert valid
    for i, difference in enumerate(("api", 2, "other-task", "other-attempt", "other-worker")):
        changed = (*binding[:i], difference, *binding[i + 1 :])
        reused = protocol.verifies(proof, changed)
        assert not reused
    monkeypatch.setenv("MTX_WORKER_LEASE_VERIFICATION_KEYS", "{}")
    with pytest.raises(ValueError, match="signing_kid"):
        load_settings(config)
    with pytest.raises(ValueError, match="require advertise_v1"):
        WorkerProtocolSettings(strict_reads=True)


@pytest.mark.parametrize(
    "field",
    ["worker_key", "integration_worker_key", "perf_worker_key", "integration_key", "jwt_key"],
)
@pytest.mark.parametrize("encoded", [False, True])
def test_protocol_key_ring_rejects_authentication_credentials(field, encoded):
    credential = "a" * (32 if encoded else 64)
    key = credential.encode().hex() if encoded else credential.upper()
    settings = replace(worker_settings(), **{field: credential})
    protocol = WorkerProtocolSettings(verification_keys={"old": key})
    with pytest.raises(ValueError, match="must differ from authentication credentials"):
        replace(settings, worker_protocol=protocol)


def test_read_lease_rejects_exact_deadline():
    now = datetime.now(UTC)
    task = WorkerTask(status="claimed", lease_expires_at=now)
    with pytest.raises(AppError) as expired:
        ensure_read_lease(task, now=now)
    assert expired.value.code == 409
