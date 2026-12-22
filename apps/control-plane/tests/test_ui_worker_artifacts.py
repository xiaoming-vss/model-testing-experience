from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from testing_agent.core.errors import AppError
from testing_agent.core.worker_protocol import WorkerProtocolSettings
from testing_agent.schemas.worker_files import WorkerFileCompleteRequest
from testing_agent.services.ui_worker_artifacts import UiWorkerArtifactService
from testing_agent.services.worker_domains.read_access import ReadIdentity, lease_binding


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["expired", "other_run", "other_claim", "missing"])
async def test_recheck_attempt_after_storage_verification(monkeypatch, change):
    task = SimpleNamespace(
        id=1,
        domain="ui",
        task_id="t",
        worker_id="w",
        run_id="r",
        status="running",
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=1),
    )
    protocol = WorkerProtocolSettings(signing_kid="k", verification_keys={"k": "12" * 32})
    identity = ReadIdentity("w", "r", protocol.sign(lease_binding(task)))
    monkeypatch.setattr(
        "testing_agent.services.ui_worker_artifacts.find_task", AsyncMock(return_value=task)
    )

    async def verify(*args):
        if change == "expired":
            task.lease_expires_at = datetime.now(UTC)
        elif change == "missing":
            task.lease_expires_at = None
        elif change == "other_run":
            task.run_id = "new"
        else:
            task.id = 2

    row = SimpleNamespace(
        resource_type="ui_worker_task",
        resource_id="t",
        project_id="p",
        uploaded_by="u",
        purpose="ui_artifact",
    )
    files = SimpleNamespace(
        session=None, get=AsyncMock(return_value=row), complete=verify, attach=AsyncMock()
    )
    tasks = SimpleNamespace(
        protocol=protocol,
        ui_artifact_authority=AsyncMock(return_value=SimpleNamespace(actor="u", project_id="p")),
    )
    service = UiWorkerArtifactService(tasks, files)
    service.bind_identity(identity)
    with pytest.raises(AppError) as denied:
        await service.complete("t", "file", WorkerFileCompleteRequest(worker_id="w"))
    assert denied.value.http_code == (403 if change == "other_claim" else 409)
    files.attach.assert_not_awaited()


@pytest.mark.parametrize("run_id", [None, "r", "stale"])
def test_artifact_ticket_accepts_legacy_and_checks_supplied_identity(monkeypatch, run_id):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from testing_agent.api.deps import get_ui_worker_artifact_service, verify_worker_token
    from testing_agent.modules.workers.routers.ui_worker import router

    task = SimpleNamespace(
        domain="ui",
        id=1,
        task_id="t",
        run_id="r",
        worker_id="w",
        status="running",
        lease_expires_at=datetime.now(UTC) + timedelta(seconds=60),
    )
    monkeypatch.setattr(
        "testing_agent.services.ui_worker_artifacts.find_task", AsyncMock(return_value=task)
    )
    files = SimpleNamespace(session=None, initiate=AsyncMock(return_value={"fileId": "f"}))
    tasks = SimpleNamespace(
        protocol=WorkerProtocolSettings(),
        ui_artifact_authority=AsyncMock(return_value=SimpleNamespace(actor="u", project_id="p")),
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[verify_worker_token] = lambda: None
    app.dependency_overrides[get_ui_worker_artifact_service] = lambda: UiWorkerArtifactService(
        tasks, files
    )
    with TestClient(app) as client:

        def post():
            return client.post(
                "/ui-worker/tasks/t/files/uploads",
                headers={"X-Worker-Id": "w", "X-Run-Id": run_id} if run_id else {},
                json={"workerId": "w", "filename": "image.png", "size": 5, "sha256": "0" * 64},
            )

        if run_id == "stale":
            with pytest.raises(AppError) as denied:
                post()
            assert denied.value.http_code == 409
            files.initiate.assert_not_awaited()
        else:
            assert post().json() == {"fileId": "f"}
