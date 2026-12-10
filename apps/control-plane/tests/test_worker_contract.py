from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from support.worker_contract import (
    FakeWorkerRepository as FakeWorkerRepository,
)
from support.worker_contract import (
    worker_contract_authority as worker_contract_authority,
)
from support.worker_contract import (
    worker_settings as worker_settings,
)

from testing_agent.api.deps import get_worker_task_service
from testing_agent.app import create_app
from testing_agent.core.config import get_settings
from testing_agent.core.errors import AppError, ErrWorkerLeaseLost
from testing_agent.handlers.ai_worker import claim_task
from testing_agent.schemas.workers import (
    WorkerClaimRequest,
    WorkerProgressRequest,
    WorkerTaskEventRequest,
)
from testing_agent.services import worker as worker_service_module
from testing_agent.services import worker_task as worker_task_service_module
from testing_agent.services.worker_domains.ui import ui_case_payload, ui_suite_payload
from testing_agent.services.worker_task import WorkerTaskService


@pytest.mark.asyncio
async def test_worker_claim_service_returns_go_style_task_payload(monkeypatch):
    task = SimpleNamespace(
        task_id="task-1",
        task_type="case_debug",
        domain="ui",
        run_id="run-1",
        suite_id="suite-1",
        case_id="case-1",
        collection_run_id="",
        collection_id="",
        generate_task_id="",
        status="pending",
        worker_id="",
        started_at=None,
        heartbeat_at=None,
        lease_expires_at=None,
    )

    async def fake_snapshot(session, domain, claimed_task):
        return {
            "taskId": claimed_task.task_id,
            "taskType": claimed_task.task_type,
            "runId": claimed_task.run_id,
        }

    monkeypatch.setattr(worker_task_service_module, "build_snapshot", fake_snapshot)

    service = WorkerTaskService(FakeWorkerRepository(task))

    payload = await service.claim("ui", WorkerClaimRequest(workerId="worker-1"))

    assert payload["taskId"] == "task-1"
    assert payload["runId"] == "run-1"
    assert "task" not in payload


def test_internal_ui_worker_claim_returns_direct_task_payload():
    class FakeWorkerService:
        async def claim(self, domain, body):
            assert domain == "ui"
            assert body.worker_id == "worker-1"
            return {
                "taskId": "task-1",
                "taskType": "case_debug",
                "runId": "run-1",
                "caseId": "case-1",
            }

    app = create_app(worker_settings())
    app.dependency_overrides[get_worker_task_service] = lambda: FakeWorkerService()
    app.dependency_overrides[get_settings] = worker_settings
    client = TestClient(app)

    response = client.post(
        "/internal/ui-worker/tasks/claim",
        headers={"X-Worker-Token": "worker-token"},
        json={"workerId": "worker-1"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "taskId": "task-1",
        "taskType": "case_debug",
        "runId": "run-1",
        "caseId": "case-1",
    }


def test_internal_api_worker_file_endpoint_streams_with_integrity_headers():
    from testing_agent.api.deps_testing import get_api_worker_file_service

    calls = []

    class FakeFileService:
        async def task_file(self, task_id, file_id, worker_id):
            calls.append((task_id, file_id, worker_id))
            row = SimpleNamespace(
                content_type="application/octet-stream",
                size=5,
                filename="payload.bin",
                sha256="abc123",
            )

            class Body:
                def iter_chunks(self, size):
                    yield b"hello"

                def close(self):
                    pass

            return row, Body()

    app = create_app(worker_settings())
    app.dependency_overrides[get_api_worker_file_service] = lambda: FakeFileService()
    app.dependency_overrides[get_settings] = worker_settings
    client = TestClient(app)

    unauthorized = client.get(
        "/internal/api-worker/tasks/task-1/files/file-1",
        params={"workerId": "worker-1"},
    )
    assert unauthorized.status_code == 401

    response = client.get(
        "/internal/api-worker/tasks/task-1/files/file-1",
        params={"workerId": "worker-1"},
        headers={"X-Worker-Token": "worker-token"},
    )

    assert response.status_code == 200
    assert response.content == b"hello"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-length"] == "5"
    assert response.headers["x-content-sha256"] == "abc123"
    assert "payload.bin" in response.headers["content-disposition"]
    assert calls == [("task-1", "file-1", "worker-1")]


def test_internal_ui_worker_claim_returns_204_when_no_task():
    class FakeWorkerService:
        async def claim(self, domain, body):
            return None

    app = create_app(worker_settings())
    app.dependency_overrides[get_worker_task_service] = lambda: FakeWorkerService()
    app.dependency_overrides[get_settings] = worker_settings
    client = TestClient(app)

    response = client.post(
        "/internal/ui-worker/tasks/claim",
        headers={"X-Worker-Token": "worker-token"},
        json={"workerId": "worker-1"},
    )

    assert response.status_code == 204
    assert not response.content


def test_internal_api_worker_completed_accepts_go_runtime_vars_json_string():
    class FakeWorkerService:
        async def complete(self, domain, task_id, body):
            assert domain == "api"
            assert task_id == "task-1"
            assert body.worker_id == "worker-1"
            assert body.runtime_vars_json == {"token": "abc"}
            return {"taskId": task_id, "workerId": body.worker_id, "status": body.status}

    app = create_app(worker_settings())
    app.dependency_overrides[get_worker_task_service] = lambda: FakeWorkerService()
    app.dependency_overrides[get_settings] = worker_settings
    client = TestClient(app)

    response = client.post(
        "/internal/api-worker/tasks/task-1/completed",
        headers={"X-Worker-Token": "worker-token"},
        json={
            "workerId": "worker-1",
            "taskId": "task-1",
            "runId": "run-1",
            "caseId": "case-1",
            "status": "success",
            "success": True,
            "startedAt": "2026-06-26T14:44:00Z",
            "finishedAt": "2026-06-26T14:44:01Z",
            "durationMs": 1000,
            "runtimeVarsJson": '{"token":"abc"}',
            "extractResults": [],
            "assertResults": [],
        },
    )

    assert response.status_code == 200
    assert response.json()["data"] == {
        "taskId": "task-1",
        "workerId": "worker-1",
        "status": "success",
    }


def test_internal_ai_worker_progress_accepts_go_string_payload_fields():
    class FakeWorkerService:
        async def progress(self, task_id, body, *, checkpoint_digest_value=None):
            assert task_id == "task-1"
            assert body.worker_id == "worker-1"
            assert body.task_id == "task-1"
            assert body.run_id == "run-1"
            assert body.current_stage == "requirement_analysis"
            assert body.stage_status == "running"
            assert body.config_json == "plain config snapshot"
            assert body.result_summary_json == "summary text"
            return {"taskId": task_id}

    app = create_app(worker_settings())
    app.dependency_overrides[get_worker_task_service] = lambda: FakeWorkerService()
    app.dependency_overrides[get_settings] = worker_settings
    client = TestClient(app)

    response = client.patch(
        "/internal/ai-worker/tasks/task-1/progress",
        headers={"X-Worker-Token": "worker-token"},
        json={
            "workerId": "worker-1",
            "taskId": "task-1",
            "attemptId": "run-1",
            "currentStage": "requirement_analysis",
            "stageStatus": "running",
            "configJson": "plain config snapshot",
            "resultYaml": "cases: []",
            "resultSummaryJson": "summary text",
        },
    )

    assert response.status_code == 204
    assert not response.content


def test_internal_ai_worker_completed_accepts_go_string_payload_fields():
    class FakeWorkerService:
        async def complete(self, domain, task_id, body):
            assert domain == "ai"
            assert task_id == "task-1"
            assert body.worker_id == "worker-1"
            assert body.config_json == "plain config snapshot"
            assert body.result_summary_json == "summary text"
            return {"taskId": task_id, "workerId": body.worker_id, "status": body.status}

    app = create_app(worker_settings())
    app.dependency_overrides[get_worker_task_service] = lambda: FakeWorkerService()
    app.dependency_overrides[get_settings] = worker_settings
    client = TestClient(app)

    response = client.post(
        "/internal/ai-worker/tasks/task-1/completed",
        headers={"X-Worker-Token": "worker-token"},
        json={
            "workerId": "worker-1",
            "taskId": "task-1",
            "attemptId": "run-1",
            "status": "success",
            "startedAt": "2026-06-28T14:08:00Z",
            "finishedAt": "2026-06-28T14:08:05Z",
            "configJson": "plain config snapshot",
            "resultYaml": "cases: []",
            "resultSummaryJson": "summary text",
        },
    )

    assert response.status_code == 204
    assert not response.content


def test_internal_ai_worker_requirement_document_download_uses_worker_token():
    from testing_agent.api.deps import get_file_service

    class Files:
        async def get(self, file_id):
            assert file_id == "file-1"
            return object()

        async def ticket(self, row):
            return {"url": "https://s3.test/file", "size": 10, "sha256": "hash"}

    class FakeWorkerService:
        async def requirement_document_ticket(self, task_id, identity, files):
            assert task_id == "worker-task-1"
            assert identity is None
            return await files.ticket(await files.get("file-1"))

    app = create_app(worker_settings())
    app.dependency_overrides[get_worker_task_service] = lambda: FakeWorkerService()
    app.dependency_overrides[get_file_service] = lambda: Files()
    app.dependency_overrides[get_settings] = worker_settings
    client = TestClient(app)

    unauthorized = client.get("/internal/ai-worker/tasks/worker-task-1/requirement-document")
    response = client.get(
        "/internal/ai-worker/tasks/worker-task-1/requirement-document",
        headers={"X-Worker-Token": "worker-token"},
    )

    assert unauthorized.status_code == 401
    assert response.status_code == 200
    assert response.json()["url"] == "https://s3.test/file"
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.asyncio
async def test_functional_case_worker_can_download_requirement_document(monkeypatch):
    class FakeRepository:
        session = object()

        async def get_requirement(self, requirement_id):
            assert requirement_id == "requirement-1"
            return SimpleNamespace(
                document_file_id="file-1", document_hash="", requirement_id=requirement_id
            )

    async def fake_find_task(session, domain, task_id):
        assert domain == "ai"
        assert task_id == "worker-task-1"
        return SimpleNamespace(
            task_id="worker-task-1",
            task_type="functional_case_generate",
            run_id="run-1",
            worker_id="worker",
            status="claimed",
            lease_expires_at=datetime.now(UTC) + timedelta(minutes=1),
        )

    monkeypatch.setattr(worker_task_service_module, "find_task", fake_find_task)
    direct = SimpleNamespace(
        authorize_read=AsyncMock(
            return_value=SimpleNamespace(
                task=SimpleNamespace(requirement_id="requirement-1", project_id="project"),
                input_snapshot={},
            )
        ),
    )
    monkeypatch.setattr(
        worker_task_service_module, "DirectStageWorkerService", lambda session: direct
    )

    row = SimpleNamespace(
        project_id="project",
        resource_type="requirement",
        resource_id="requirement-1",
        purpose="requirement",
        status="attached",
    )
    files = SimpleNamespace(
        get=AsyncMock(return_value=row), ticket=AsyncMock(return_value={"size": 42})
    )
    ticket = await WorkerTaskService(FakeRepository()).requirement_document_ticket(
        "worker-task-1", None, files
    )
    files.get.assert_awaited_once_with("file-1")
    assert ticket["size"] == 42


@pytest.mark.asyncio
async def test_ai_worker_claim_rejects_legacy_run_without_changing_it():
    task = SimpleNamespace(
        task_id="worker-task-1",
        task_type="api_case_generate",
        domain="ai",
        run_id="run-1",
        suite_id="",
        case_id="",
        collection_run_id="",
        collection_id="",
        generate_task_id="generate-task-1",
        llm_connection_id="llm-1",
        status="pending",
        worker_id="",
        heartbeat_at=None,
        lease_expires_at=None,
    )
    run = SimpleNamespace(
        run_id="run-1",
        project_id="project-1",
        sprint_id="sprint-1",
        requirement_id="requirement-1",
        checkpoint_enabled=False,
        current_stage="queued",
        stage_status="pending",
        status="pending",
    )

    class FakeAiWorkerRepository(FakeWorkerRepository):
        async def claim_pending(self, domain: str):
            return task if domain == "ai" else None

        async def get_ai_run(self, run_id: str):
            assert run_id == "run-1"
            return run

    service = WorkerTaskService(FakeAiWorkerRepository(task))

    with pytest.raises(AppError, match="AI 队列未关联有效的阶段尝试") as exc:
        await service.claim("ai", WorkerClaimRequest(workerId="worker-1"))
    assert exc.value.http_code == 400
    assert task.status == "pending"
    assert run.status == "pending"


@pytest.mark.asyncio
async def test_ai_worker_started_updates_run_status_to_running_rejects_legacy_queue(monkeypatch):
    task = SimpleNamespace(
        task_id="worker-task-1",
        domain="ai",
        run_id="run-1",
        status="claimed",
        worker_id="worker-1",
        heartbeat_at=None,
        lease_expires_at=None,
        started_at=None,
        finished_at=None,
        error_message="",
    )
    run = SimpleNamespace(
        run_id="run-1",
        status="claimed",
        checkpoint_enabled=True,
        stage_status="pending",
        started_at=None,
    )

    class FakeAiWorkerRepository(FakeWorkerRepository):
        async def get_ai_run(self, run_id: str):
            assert run_id == "run-1"
            return run

    async def fake_find_task(session, domain, task_id):
        assert domain == "ai"
        assert task_id == "worker-task-1"
        return task

    monkeypatch.setattr(worker_task_service_module, "find_task", fake_find_task)
    service = WorkerTaskService(FakeAiWorkerRepository(task))

    with pytest.raises(AppError) as rejected:
        await service.started(
            "ai",
            "worker-task-1",
            WorkerTaskEventRequest(
                workerId="worker-1",
                startedAt="2026-06-28T14:08:00Z",
            ),
        )
    assert rejected.value.http_code == 404
    assert task.status == "claimed"
    assert run.status == "claimed"


def direct_stage_snapshot(run, worker, stage):
    from testing_agent.services.stage_storage.payload import worker_payloads

    source = run.snapshot_json
    task = SimpleNamespace(
        task_id=worker.generate_task_id,
        task_type=worker.task_type,
        name=source.get("name", ""),
        project_id=source.get("projectId", ""),
        sprint_id=source.get("sprintId", ""),
        requirement_id=source.get("requirementId", ""),
    )
    authority = SimpleNamespace(
        task=task,
        attempt_id=run.run_id,
        revision_instruction=None,
        input_snapshot={"source": source, "config": run.config_json, "llmConnectionId": "llm"},
    )
    return worker_payloads(authority, worker, stage_name=stage, lease_seconds=30)[1]


@pytest.mark.asyncio
async def test_generic_worker_dispatch_rejects_ai_ledger_fallback():
    task = SimpleNamespace(task_id="old", run_id="old")
    with pytest.raises(AppError) as snapshot:
        await worker_service_module.build_snapshot(None, "ai", task)
    assert snapshot.value.http_code == 404
    with pytest.raises(AppError) as completion:
        await worker_service_module.complete_domain_run(
            None, "ai", task, WorkerTaskEventRequest(workerId="node")
        )
    assert completion.value.http_code == 404


@pytest.mark.asyncio
async def test_generic_worker_dispatch_rejects_perf_completion():
    task = SimpleNamespace(task_id="perf", run_id="perf-run")
    with pytest.raises(AppError) as completion:
        await worker_service_module.complete_domain_run(
            None, "perf", task, WorkerTaskEventRequest(workerId="node")
        )
    assert completion.value.http_code == 404


@pytest.mark.asyncio
async def test_ai_worker_snapshot_returns_go_style_run_payload():
    task = SimpleNamespace(
        task_id="worker-task-1",
        task_type="functional_case_generate",
        domain="ai",
        run_id="run-1",
        generate_task_id="generate-task-1",
    )
    run = SimpleNamespace(
        run_id="run-1",
        checkpoint_enabled=True,
        current_stage="requirement_analysis",
        config_json={"temperature": 0.2},
        snapshot_json={
            "taskId": "generate-task-1",
            "attemptId": "run-1",
            "taskType": "functional_case_generate",
            "name": "Generate function cases",
            "projectId": "project-1",
            "sprintId": "sprint-1",
            "requirementId": "requirement-1",
            "sourceType": "requirement",
            "sourceFormat": "requirement_understanding_json",
            "sourceFormatVersion": "0.2",
            "sourceContent": '{"artifactType":"readable_requirement_material"}',
            "instruction": "cover edge cases",
        },
    )

    payload = direct_stage_snapshot(run, task, "requirement_analysis")

    assert payload == {
        "taskType": "functional_case_generate",
        "checkpointEnabled": True,
        "currentStage": "requirement_analysis",
        "configJson": '{"temperature": 0.2}',
        "run": {
            "taskId": "generate-task-1",
            "attemptId": "run-1",
            "taskType": "functional_case_generate",
            "name": "Generate function cases",
            "projectId": "project-1",
            "sprintId": "sprint-1",
            "requirementId": "requirement-1",
            "sourceType": "requirement",
            "sourceFormat": "requirement_understanding_json",
            "sourceFormatVersion": "0.2",
            "sourceContent": '{"artifactType":"readable_requirement_material"}',
            "instruction": "cover edge cases",
        },
    }


@pytest.mark.asyncio
async def test_functional_case_worker_snapshot_does_not_expose_requirement_document_url():
    task = SimpleNamespace(
        task_id="worker-task-1",
        task_type="functional_case_generate",
        domain="ai",
        run_id="run-1",
        generate_task_id="generate-task-1",
    )
    run = SimpleNamespace(
        run_id="run-1",
        checkpoint_enabled=False,
        current_stage="",
        config_json={},
        snapshot_json={
            "taskId": "generate-task-1",
            "runId": "run-1",
            "taskType": "functional_case_generate",
            "sourceType": "requirement",
            "sourceFormat": "requirement_understanding_json",
            "sourceFormatVersion": "0.2",
            "sourceContent": '{"artifactType":"readable_requirement_material"}',
        },
    )

    payload = direct_stage_snapshot(run, task, "requirement_analysis")

    assert "documentDownloadUrl" not in payload["run"]
    assert payload["run"]["sourceContent"] == ('{"artifactType":"readable_requirement_material"}')


@pytest.mark.asyncio
async def test_ai_worker_snapshot_returns_go_style_requirement_analysis_payload():
    task = SimpleNamespace(
        task_id="worker-task-1",
        task_type="requirement_analysis",
        domain="ai",
        run_id="run-1",
        generate_task_id="generate-task-1",
    )
    run = SimpleNamespace(
        run_id="run-1",
        checkpoint_enabled=False,
        current_stage="",
        config_json={"temperature": 0.2},
        snapshot_json={
            "taskId": "generate-task-1",
            "attemptId": "run-1",
            "taskType": "requirement_analysis",
            "name": "Analyze requirement",
            "projectId": "project-1",
            "sprintId": "sprint-1",
            "requirementId": "requirement-1",
            "documentType": "richtext",
            "documentDownloadUrl": "/v1/requirements/requirement-1/download",
            "sourceContent": "requirement doc",
            "instruction": "find ambiguities",
        },
    )

    payload = direct_stage_snapshot(run, task, "extracting_text")

    assert payload == {
        "taskType": "requirement_analysis",
        "checkpointEnabled": True,
        "currentStage": "extracting_text",
        "configJson": '{"temperature": 0.2}',
        "run": {
            "taskId": "generate-task-1",
            "attemptId": "run-1",
            "taskType": "requirement_analysis",
            "name": "Analyze requirement",
            "projectId": "project-1",
            "sprintId": "sprint-1",
            "requirementId": "requirement-1",
            "documentType": "richtext",
            "sourceContent": "requirement doc",
            "documentDownloadUrl": ("/internal/ai-worker/tasks/worker-task-1/requirement-document"),
            "instruction": "find ambiguities",
        },
    }


@pytest.mark.asyncio
async def test_ai_worker_snapshot_supports_requirement_review_stage():
    task = SimpleNamespace(
        task_id="worker-task-1",
        task_type="requirement_analysis",
        domain="ai",
        run_id="run-1",
        generate_task_id="generate-task-1",
    )
    run = SimpleNamespace(
        run_id="run-1",
        checkpoint_enabled=False,
        current_stage="requirement_review",
        config_json={"temperature": 0.2},
        snapshot_json={
            "taskId": "generate-task-1",
            "attemptId": "run-1",
            "taskType": "requirement_analysis",
            "name": "Analyze requirement",
            "projectId": "project-1",
            "sprintId": "sprint-1",
            "requirementId": "requirement-1",
            "documentType": "richtext",
            "documentDownloadUrl": "/v1/requirements/requirement-1/download",
            "sourceContent": "requirement doc",
            "instruction": "find ambiguities",
        },
    )

    payload = direct_stage_snapshot(run, task, "requirement_review")

    assert payload["currentStage"] == "requirement_review"
    assert payload["checkpointEnabled"] is True
    assert payload["configJson"] == '{"temperature": 0.2}'
    assert payload["run"]["documentDownloadUrl"] == (
        "/internal/ai-worker/tasks/worker-task-1/requirement-document"
    )


@pytest.mark.asyncio
async def test_legacy_checkpoint_progress_is_rejected(
    monkeypatch,
):
    task = SimpleNamespace(
        task_id="worker-task-1",
        task_type="functional_case_generate",
        worker_id="worker-1",
        status="running",
        run_id="run-1",
        heartbeat_at=None,
        lease_expires_at=None,
        finished_at=None,
        error_message="",
    )
    run = SimpleNamespace(
        run_id="run-1",
        checkpoint_enabled=True,
        current_stage="requirement_analysis",
        stage_status="running",
        status="running",
        config_json={},
        result_yaml="",
        result_summary_json={},
        error_message="",
    )

    class FakeRepository(FakeWorkerRepository):
        async def get_ai_run(self, run_id: str):
            assert run_id == "run-1"
            return run

    async def fake_find_task(session, domain, task_id):
        assert domain == "ai"
        assert task_id == "worker-task-1"
        return task

    monkeypatch.setattr(worker_task_service_module, "find_task", fake_find_task)
    service = WorkerTaskService(FakeRepository(task))

    with pytest.raises(AppError) as rejected:
        await service.progress(
            "worker-task-1",
            WorkerProgressRequest(
                workerId="worker-1",
                taskId="worker-task-1",
                runId="run-1",
                currentStage="requirement_analysis",
                stageStatus="waiting_review",
                configJson='{"enhancedText":"需求"}',
                resultYaml='{"cases":[]}',
                resultSummaryJson='{"status":"running"}',
            ),
        )
    assert rejected.value.http_code == 404
    assert task.status == "running"
    assert run.status == "running"


@pytest.mark.asyncio
@pytest.mark.parametrize("case_id", ["case-1", None, "", "another-case"])
async def test_api_collection_item_complete_creates_case_run_and_binds_item(
    monkeypatch, caplog, case_id
):
    task = SimpleNamespace(
        task_id="task-1",
        run_id="collection-run-1",
        status="running",
        task_type="api_collection_run",
        worker_id="worker-1",
        collection_run_id="collection-run-1",
        collection_id="collection-1",
    )
    item = SimpleNamespace(
        item_id="item-1",
        collection_run_id="collection-run-1",
        case_id="case-1",
        case_run_id=None,
        status="running",
        started_at=None,
        finished_at=None,
        duration_ms=0,
        error_message="",
    )
    collection_run = SimpleNamespace(
        collection_id="collection-1",
        collection_run_id="collection-run-1",
        requirement_id="requirement-1",
        requirement_name="requirement",
        sprint_id="sprint-1",
        sprint_name="sprint",
        project_id="project-1",
        environment_id="env-1",
        trigger_user_id="user-1",
        trigger_type="manual",
        success_count=0,
    )

    class FakeApiItemRepository(FakeWorkerRepository):
        def __init__(self):
            super().__init__(task)
            self.added = []

        async def api_collection_result_parents(self, task_id: str, item_id: str):
            assert (task_id, item_id) == ("task-1", "item-1")
            return item.case_id, collection_run.environment_id

        async def rollback(self):
            pass

        async def lock_api_result_parents(self, case_ids, environment_id):
            assert case_ids == [item.case_id]
            assert environment_id == collection_run.environment_id

        async def get_api_item(self, item_id: str):
            assert item_id == "item-1"
            return item

        async def get_api_collection_run(self, collection_run_id: str):
            assert collection_run_id == "collection-run-1"
            return collection_run

        def add(self, row):
            self.added.append(row)

    async def fake_find_task(session, domain, task_id):
        assert domain == "api"
        assert task_id == "task-1"
        return task

    saved_extract_vars = []

    async def fake_save_extracted_environment_vars(
        session, environment_id, extract_results, *, actor
    ):
        saved_extract_vars.append((environment_id, extract_results))
        return []

    repository = FakeApiItemRepository()
    monkeypatch.setattr(worker_task_service_module, "find_task", fake_find_task)
    monkeypatch.setattr(
        "testing_agent.services.worker_domains.api.save_extracted_environment_vars",
        fake_save_extracted_environment_vars,
    )
    monkeypatch.setattr(worker_task_service_module, "new_id", lambda: "case-run-1", raising=False)
    service = WorkerTaskService(repository)
    body = WorkerTaskEventRequest(
        workerId="worker-1",
        runId="",
        caseId=case_id,
        status="success",
        startedAt="2026-06-26T14:44:00Z",
        finishedAt="2026-06-26T14:44:01Z",
        durationMs=1000,
        request={"method": "GET", "url": "https://api.example.test/ping"},
        response={"statusCode": 200, "body": "ok"},
        runtimeVarsJson={"token": "abc"},
        extractResults=[{"success": True, "varKey": "token", "value": "abc"}],
        assertResults=[{"success": True}],
    )

    if case_id == "another-case":
        with pytest.raises(AppError, match="caseId") as exc:
            await service.complete_api_collection_item("task-1", "item-1", body)
        assert exc.value.http_code == 400
        assert item.status == "running"
        assert item.case_run_id is None
        assert repository.added == saved_extract_vars == []
        assert any(
            (record.task_id, record.run_id, record.item_id, record.case_id)
            == ("task-1", "collection-run-1", "item-1", "case-1")
            for record in caplog.records
            if hasattr(record, "item_id")
        )
        return

    await service.complete_api_collection_item("task-1", "item-1", body)

    assert item.case_run_id == "case-run-1"
    assert collection_run.success_count == 1
    await service.complete_api_collection_item("task-1", "item-1", body)
    assert collection_run.success_count == 1
    assert len(repository.added) == 1
    case_run = repository.added[0]
    assert case_run.run_id == "case-run-1"
    assert case_run.collection_run_id == "collection-run-1"
    assert case_run.case_id == "case-1"
    assert case_run.status == "success"
    assert case_run.request_snapshot_json == {
        "method": "GET",
        "url": "https://api.example.test/ping",
    }
    assert case_run.response_snapshot_json == {"statusCode": 200, "body": "ok"}
    assert case_run.runtime_vars_json == {"token": "abc"}
    assert case_run.extract_results_json == [{"success": True, "varKey": "token", "value": "abc"}]
    assert case_run.assert_results_json == [{"success": True}]
    assert saved_extract_vars == [
        ("env-1", [{"success": True, "varKey": "token", "value": "abc"}]),
    ]


def test_internal_ui_worker_snapshot_returns_direct_payload():
    class FakeWorkerService:
        async def snapshot(self, domain, task_id, identity):
            assert domain == "ui"
            assert task_id == "task-1"
            return {
                "taskId": "task-1",
                "taskType": "case_debug",
                "runId": "run-1",
                "caseRun": {"runId": "run-1"},
            }

    app = create_app(worker_settings())
    app.dependency_overrides[get_worker_task_service] = lambda: FakeWorkerService()
    app.dependency_overrides[get_settings] = worker_settings
    client = TestClient(app)

    response = client.get(
        "/internal/ui-worker/tasks/task-1/snapshot",
        headers={"X-Worker-Token": "worker-token"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "taskId": "task-1",
        "taskType": "case_debug",
        "runId": "run-1",
        "caseRun": {"runId": "run-1"},
    }


@pytest.mark.asyncio
async def test_api_worker_claim_queues_owner_run_and_uses_go_lease_seconds():
    task = SimpleNamespace(
        task_id="task-1",
        task_type="api_case_debug",
        domain="api",
        run_id="run-1",
        suite_id="",
        case_id="case-1",
        collection_run_id="",
        collection_id="collection-1",
        generate_task_id="",
        status="pending",
        worker_id="",
        started_at=None,
        heartbeat_at=None,
        lease_expires_at=None,
    )
    run = SimpleNamespace(run_id="run-1", status="pending")

    class FakeApiWorkerRepository(FakeWorkerRepository):
        async def claim_pending(self, domain: str):
            return task if domain == "api" else None

        async def get_api_run(self, run_id: str):
            assert run_id == "run-1"
            return run

    service = WorkerTaskService(FakeApiWorkerRepository(task))

    payload = await service.claim("api", WorkerClaimRequest(workerId="worker-1"))

    assert payload["leaseSeconds"] == 30
    assert payload["taskId"] == "task-1"
    assert run.status == "queued"


def test_internal_ui_worker_started_returns_204_like_go_contract():
    class FakeWorkerService:
        async def started(self, domain, task_id, body):
            assert domain == "ui"
            assert task_id == "task-1"
            assert body.worker_id == "worker-1"
            return {"taskId": task_id}

    app = create_app(worker_settings())
    app.dependency_overrides[get_worker_task_service] = lambda: FakeWorkerService()
    app.dependency_overrides[get_settings] = worker_settings
    client = TestClient(app)

    response = client.post(
        "/internal/ui-worker/tasks/task-1/started",
        headers={"X-Worker-Token": "worker-token"},
        json={"workerId": "worker-1", "startedAt": "2026-06-28T14:08:00Z"},
    )

    assert response.status_code == 204
    assert not response.content


def test_internal_ui_worker_heartbeat_without_a_live_lease_is_a_409():
    # Workers end the execution on this status; a 400 would read as a request they sent wrong.
    class FakeWorkerService:
        async def heartbeat(self, domain, task_id, body):
            raise ErrWorkerLeaseLost()

    app = create_app(worker_settings())
    app.dependency_overrides[get_worker_task_service] = lambda: FakeWorkerService()
    app.dependency_overrides[get_settings] = worker_settings
    client = TestClient(app)

    response = client.post(
        "/internal/ui-worker/tasks/task-1/heartbeat",
        headers={"X-Worker-Token": "worker-token"},
        json={"workerId": "worker-1", "heartbeatAt": "2026-06-28T14:08:00Z"},
    )

    assert response.status_code == 409
    assert response.json()["code"] == 409


@pytest.mark.asyncio
async def test_ui_case_payload_keeps_steps_json_array_for_worker():
    class FakeSession:
        async def scalar(self, statement):
            return SimpleNamespace(
                case_id="case-1",
                suite_id="suite-1",
                name="Login",
                enabled=True,
                order_no=1,
                steps_json=[{"keyword": "goto", "url": "https://example.test"}],
            )

    payload = await ui_case_payload(FakeSession(), "case-1")

    assert payload["stepsJson"] == [{"keyword": "goto", "url": "https://example.test"}]


def test_ui_suite_payload_includes_screenshot_policy_for_worker():
    payload = ui_suite_payload(
        SimpleNamespace(
            suite_id="suite-1",
            name="Login Suite",
            headless=True,
            slow_mo_ms=100,
            viewport_width=1440,
            viewport_height=900,
            default_step_timeout_ms=30000,
            screenshot_policy="after_each_step",
        )
    )

    assert payload == {
        "suiteId": "suite-1",
        "name": "Login Suite",
        "headless": True,
        "slowMoMs": 100,
        "viewportWidth": 1440,
        "viewportHeight": 900,
        "defaultStepTimeoutMs": 30000,
        "screenshotPolicy": "after_each_step",
    }


def test_ui_suite_payload_defaults_screenshot_policy_for_worker():
    payload = ui_suite_payload(
        SimpleNamespace(
            suite_id="suite-1",
            name="Login Suite",
            headless=None,
            slow_mo_ms=None,
            viewport_width=None,
            viewport_height=None,
            default_step_timeout_ms=None,
        )
    )

    assert payload["screenshotPolicy"] == "on_failure"


def test_ui_case_generate_ai_worker_http_lifecycle_and_token_contract():
    events = []

    class FakeWorkerService:
        async def claim(self, domain, body):
            assert domain == "ai"
            assert body.worker_id == "worker-1"
            events.append("claim")
            return {
                "taskId": "worker-task-1",
                "taskType": "ui_case_generate",
                "attemptId": "run-1",
                "generateTaskId": "generate-task-1",
            }

        async def snapshot(self, domain, task_id, identity):
            assert (domain, task_id) == ("ai", "worker-task-1")
            events.append("snapshot")
            return {
                "taskType": "ui_case_generate",
                "sourceKind": "repository",
                "sourceRepository": {"repositoryId": "repo-1", "commit": "a1b2c3d"},
                "gitlabCredentialsUrl": (
                    "/internal/ai-worker/tasks/worker-task-1/gitlab-credentials"
                ),
            }

        async def started(self, domain, task_id, body):
            assert (domain, task_id, body.worker_id) == (
                "ai",
                "worker-task-1",
                "worker-1",
            )
            events.append("started")

        async def heartbeat(self, domain, task_id, body):
            assert (domain, task_id, body.worker_id) == (
                "ai",
                "worker-task-1",
                "worker-1",
            )
            events.append("heartbeat")

        async def progress(self, task_id, body, *, checkpoint_digest_value=None):
            assert (task_id, body.worker_id, body.current_stage) == (
                "worker-task-1",
                "worker-1",
                "generating",
            )
            events.append("progress")

        async def complete(self, domain, task_id, body):
            assert (domain, task_id, body.worker_id, body.status) == (
                "ai",
                "worker-task-1",
                "worker-1",
                "success",
            )
            events.append("complete")

    app = create_app(worker_settings())
    app.dependency_overrides[get_worker_task_service] = lambda: FakeWorkerService()
    app.dependency_overrides[get_settings] = worker_settings
    client = TestClient(app)
    headers = {"X-Worker-Token": "worker-token"}
    event = {"workerId": "worker-1", "taskId": "worker-task-1", "attemptId": "run-1"}

    unauthorized = client.post("/internal/ai-worker/tasks/claim", json={"workerId": "worker-1"})
    claimed = client.post(
        "/internal/ai-worker/tasks/claim", headers=headers, json={"workerId": "worker-1"}
    )
    snapshot = client.get("/internal/ai-worker/tasks/worker-task-1/snapshot", headers=headers)
    started = client.post(
        "/internal/ai-worker/tasks/worker-task-1/started", headers=headers, json=event
    )
    heartbeat_response = client.post(
        "/internal/ai-worker/tasks/worker-task-1/heartbeat", headers=headers, json=event
    )
    progress = client.patch(
        "/internal/ai-worker/tasks/worker-task-1/progress",
        headers=headers,
        json={**event, "currentStage": "generating", "stageStatus": "running"},
    )
    completed = client.post(
        "/internal/ai-worker/tasks/worker-task-1/completed",
        headers=headers,
        json={**event, "status": "success", "resultYaml": "cases: []"},
    )

    assert unauthorized.status_code == 401
    assert claimed.status_code == 200
    assert claimed.json()["taskType"] == "ui_case_generate"
    assert claimed.json()["attemptId"] == "run-1"
    assert snapshot.status_code == 200
    assert snapshot.json()["taskType"] == "ui_case_generate"
    assert [started.status_code, heartbeat_response.status_code, progress.status_code] == [
        204,
        204,
        204,
    ]
    assert completed.status_code == 204
    assert events == ["claim", "snapshot", "started", "heartbeat", "progress", "complete"]


@pytest.mark.asyncio
async def test_ai_claim_rejects_missing_attempt_identity():
    class MissingIdentityService:
        async def claim(self, domain, body):
            return {"taskId": "task-1", "taskType": "api_case_generate", "attemptId": ""}

    with pytest.raises(AppError) as exc:
        await claim_task(WorkerClaimRequest(worker_id="node"), MissingIdentityService())

    assert exc.value.code == 400


@pytest.mark.asyncio
async def test_ai_claim_keeps_the_attempt_identity():
    class Service:
        async def claim(self, domain, body):
            return {"taskId": "task-1", "taskType": "api_case_generate", "attemptId": "run-1"}

    payload = await claim_task(WorkerClaimRequest(worker_id="node"), Service())

    assert payload.attempt_id == "run-1"
