"""Multipart file parts for API cases: binding, run checks and worker delivery."""

import hashlib
import json
from datetime import timedelta

import pytest
from sqlalchemy import select
from support.api_case_files import (
    api_scope,
    case_body,
    collection_task,
    fetch_worker_file,
    file_ref,
    single_task,
    start_task,
)
from support.stored_files import files as files
from support.stored_files import longtext_sqlite as longtext_sqlite
from support.stored_files import upload

from testing_agent.core.errors import AppError
from testing_agent.core.utc import naive_utcnow
from testing_agent.models.api_case import ApiCase
from testing_agent.repositories.api_case import ApiCaseRepository
from testing_agent.repositories.api_collection_run import ApiCollectionRunRepository
from testing_agent.repositories.worker_task import WorkerTaskRepository
from testing_agent.schemas.api_run import RunApiCaseRequest, RunApiCollectionRequest
from testing_agent.schemas.workers import WorkerTaskEventRequest
from testing_agent.services.api_case import ApiCaseService
from testing_agent.services.api_collection_run import ApiCollectionRunService
from testing_agent.services.test_run_stop import stop_run
from testing_agent.services.worker_task import WorkerTaskService


async def completed_upload(files, content: bytes, filename: str, purpose="api_case_file"):
    row, _ = await upload(files, content, filename, purpose)
    await files.complete("owner", row.file_id)
    return row


@pytest.mark.asyncio
async def test_multipart_case_binds_files_and_replaces_stale_ones(files):
    await api_scope(files.session)
    service = ApiCaseService(ApiCaseRepository(files.session), files=files)
    first = await completed_upload(files, b"first-bytes", "first.bin")
    second = await completed_upload(files, b"second-bytes", "second.bin")

    created = await service.create("owner", "c", case_body(files=[file_ref("file", first.file_id)]))
    assert created["bodyType"] == "multipart"
    assert created["files"] == [
        {
            "field": "file",
            "fileId": first.file_id,
            "filename": "first.bin",
            "contentType": "application/octet-stream",
            "size": len(b"first-bytes"),
            "sha256": hashlib.sha256(b"first-bytes").hexdigest(),
        }
    ]
    first_row = await files.get(first.file_id)
    assert (first_row.status, first_row.resource_type, first_row.resource_id) == (
        "attached",
        "api_case",
        created["caseId"],
    )

    updated = await service.update(
        "owner",
        created["caseId"],
        {"files": [file_ref("attachment", second.file_id)]},
    )
    assert updated["files"][0]["field"] == "attachment"
    assert updated["files"][0]["fileId"] == second.file_id
    assert updated["files"][0]["filename"] == "second.bin"
    first_id = first.file_id
    second_id = second.file_id
    (await files.get(second_id)).expires_at = naive_utcnow() - timedelta(seconds=1)
    await files.session.commit()
    await files.cleanup()
    with pytest.raises(AppError):
        await files.get(first_id)
    assert (await files.get(second_id)).status == "attached"

    updated = await service.update("owner", created["caseId"], {"bodyType": "json"})
    assert updated["files"] == []
    await files.cleanup()
    with pytest.raises(AppError):
        await files.get(second_id)


@pytest.mark.asyncio
async def test_files_require_multipart_and_matching_purpose(files):
    await api_scope(files.session)
    service = ApiCaseService(ApiCaseRepository(files.session), files=files)
    requirement_file = await completed_upload(files, b"notes", "notes.html", "requirement")
    requirement_file_id = requirement_file.file_id

    with pytest.raises(AppError) as rejected:
        await service.create(
            "owner",
            "c",
            case_body(files=[file_ref("file", requirement_file_id)]),
        )
    assert rejected.value.http_code == 409
    await files.session.rollback()

    with pytest.raises(AppError) as rejected:
        await service.create(
            "owner",
            "c",
            case_body(body_type="json", files=[file_ref("file", requirement_file_id)]),
        )
    assert rejected.value.http_code == 400
    await files.session.rollback()

    with pytest.raises(AppError) as rejected:
        await service.create(
            "owner",
            "cq",
            case_body(files=[file_ref("file", requirement_file_id)]),
        )
    assert rejected.value.http_code == 403
    await files.session.rollback()


@pytest.mark.asyncio
async def test_case_file_limits_and_duplicate_references(files):
    await api_scope(files.session)
    service = ApiCaseService(ApiCaseRepository(files.session), files=files)
    with pytest.raises(AppError) as rejected:
        await service.create(
            "owner",
            "c",
            case_body(files=[file_ref(f"field-{index}", "") for index in range(11)]),
        )
    assert rejected.value.http_code == 400
    await files.session.rollback()

    shared = await completed_upload(files, b"shared", "shared.bin")
    shared_file_id = shared.file_id
    with pytest.raises(AppError) as rejected:
        await service.create(
            "owner",
            "c",
            case_body(
                files=[
                    file_ref("first", shared_file_id),
                    file_ref("second", shared_file_id),
                ]
            ),
        )
    assert rejected.value.http_code == 400


@pytest.mark.asyncio
async def test_unbound_placeholder_blocks_single_and_collection_runs(files):
    await api_scope(files.session)
    service = ApiCaseService(ApiCaseRepository(files.session), files=files)
    collection_runs = ApiCollectionRunService(ApiCollectionRunRepository(files.session))
    created = await service.create("owner", "c", case_body(files=[file_ref("avatar", "")]))

    with pytest.raises(AppError) as rejected:
        await service.run("owner", created["caseId"], RunApiCaseRequest(environment_id="env"))
    assert rejected.value.http_code == 400
    assert "avatar" in str(rejected.value)

    with pytest.raises(AppError) as rejected:
        await collection_runs.run("owner", "c", RunApiCollectionRequest(environment_id="env"))
    assert rejected.value.http_code == 400
    assert "avatar" in str(rejected.value)

    bound = await completed_upload(files, b"avatar-bytes", "avatar.dat")
    await service.update("owner", created["caseId"], {"files": [file_ref("avatar", bound.file_id)]})
    run = await service.run("owner", created["caseId"], RunApiCaseRequest(environment_id="env"))
    request = run["request"]
    assert request["bodyType"] == "multipart"
    assert request["files"][0]["fileId"] == bound.file_id
    assert "Content-Type" not in json.loads(request["headersJson"])
    assert json.loads(request["body"]) == {"remark": "hello"}

    collection_run = await collection_runs.run(
        "owner", "c", RunApiCollectionRequest(environment_id="env")
    )
    assert collection_run["totalCount"] == 1


@pytest.mark.asyncio
async def test_worker_downloads_bound_file_for_single_run(files):
    await api_scope(files.session)
    service = ApiCaseService(ApiCaseRepository(files.session), files=files)
    content = b"single-run-bytes"
    bound = await completed_upload(files, content, "payload.bin")
    created = await service.create("owner", "c", case_body(files=[file_ref("file", bound.file_id)]))
    run = await service.run("owner", created["caseId"], RunApiCaseRequest(environment_id="env"))
    task = await single_task(files, run["runId"])
    await start_task(files, task)

    row, body = await fetch_worker_file(files, task.task_id, bound.file_id, "worker-1")
    assert row.file_id == bound.file_id
    assert body.read() == content

    with pytest.raises(AppError) as rejected:
        await fetch_worker_file(files, task.task_id, bound.file_id, "worker-2")
    assert rejected.value.http_code == 403

    unfrozen = await completed_upload(files, b"not-in-snapshot", "extra.bin")
    await files.attach(
        "owner",
        unfrozen.file_id,
        "p",
        "api_case",
        created["caseId"],
        purpose="api_case_file",
    )
    await files.session.commit()
    with pytest.raises(AppError) as rejected:
        await fetch_worker_file(files, task.task_id, unfrozen.file_id, "worker-1")
    assert rejected.value.http_code == 404

    # Delivery does not accept objects already transferred to the collector.
    bound_row = await files.get(bound.file_id)
    bound_row.status = "deleting"
    await files.session.commit()
    with pytest.raises(AppError) as rejected:
        await fetch_worker_file(files, task.task_id, bound.file_id, "worker-1")
    assert rejected.value.http_code == 404


@pytest.mark.asyncio
async def test_worker_download_checks_collection_run_items(files):
    await api_scope(files.session)
    service = ApiCaseService(ApiCaseRepository(files.session), files=files)
    collection_runs = ApiCollectionRunService(ApiCollectionRunRepository(files.session))
    content = b"collection-run-bytes"
    first_file = await completed_upload(files, content, "payload.bin")
    await service.create("owner", "c", case_body(files=[file_ref("file", first_file.file_id)]))
    run = await collection_runs.run("owner", "c", RunApiCollectionRequest(environment_id="env"))
    task = await collection_task(files, run["collectionRunId"])
    await start_task(files, task)

    _, body = await fetch_worker_file(files, task.task_id, first_file.file_id, "worker-1")
    assert body.read() == content

    # The run item list is frozen at creation; a case added later is not covered.
    late_file = await completed_upload(files, b"late-bytes", "late.bin")
    await service.create(
        "owner",
        "c",
        case_body(name="后建用例", files=[file_ref("file", late_file.file_id)]),
    )
    with pytest.raises(AppError) as rejected:
        await fetch_worker_file(files, task.task_id, late_file.file_id, "worker-1")
    assert rejected.value.http_code == 404

    late_run = await collection_runs.run(
        "owner", "c", RunApiCollectionRequest(environment_id="env")
    )
    assert late_run["totalCount"] == 2
    late_task = await collection_task(files, late_run["collectionRunId"])
    await start_task(files, late_task)
    _, late_body = await fetch_worker_file(files, late_task.task_id, late_file.file_id, "worker-1")
    assert late_body.read() == b"late-bytes"


@pytest.mark.asyncio
async def test_delete_case_releases_its_files(files):
    await api_scope(files.session)
    service = ApiCaseService(ApiCaseRepository(files.session), files=files)
    bound = await completed_upload(files, b"to-delete", "delete.bin")
    created = await service.create("owner", "c", case_body(files=[file_ref("file", bound.file_id)]))

    file_id = bound.file_id
    await service.run("owner", created["caseId"], RunApiCaseRequest(environment_id="env"))
    await service.delete("owner", created["caseId"])
    await files.cleanup()
    with pytest.raises(AppError):
        await files.get(file_id)
    assert (
        await files.session.scalar(select(ApiCase).where(ApiCase.case_id == created["caseId"]))
        is None
    )


@pytest.mark.asyncio
async def test_removed_file_survives_each_executable_task_and_is_then_collected(files):
    session = files.session
    await api_scope(session)
    cases = ApiCaseService(ApiCaseRepository(session), files=files)
    runs = ApiCollectionRunService(ApiCollectionRunRepository(session))
    worker = WorkerTaskService(WorkerTaskRepository(session))
    old = await completed_upload(files, b"private-original", "private.csv")
    file_id = old.file_id
    case = await cases.create("owner", "c", case_body(files=[file_ref("file", file_id)]))
    case_id = case["caseId"]
    previous = RunApiCollectionRequest(environment_id="env")
    canceled_id = (await runs.run("owner", "c", previous))["collectionRunId"]
    collection_id = (await runs.run("owner", "c", previous))["collectionRunId"]
    single_id = (await cases.run("owner", case_id, RunApiCaseRequest(environment_id="env")))[
        "runId"
    ]
    single = await single_task(files, single_id)
    collection = await collection_task(files, collection_id)
    await start_task(files, collection)
    await start_task(files, single)
    snapshot = await worker.snapshot("api", collection.task_id)
    saved = snapshot["collectionRun"]["items"][0]["caseRun"]["requestTemplate"]
    assert saved["files"][0]["fileId"] == file_id
    ids = (collection.task_id, single.task_id)

    await cases.update("owner", case_id, {"bodyType": "json", "bodyJson": {"changed": True}})
    with pytest.raises(AppError, match="已从用例移除"):
        await cases.update(
            "owner", case_id, {"bodyType": "multipart", "files": [file_ref("file", file_id)]}
        )
    await session.rollback()

    async def sweep():
        row = await files.get(file_id)
        row.expires_at = naive_utcnow() - timedelta(seconds=1)
        await session.commit()
        await files.cleanup()

    await sweep()
    for identity in ids:
        for _ in range(2):
            _, stream = await fetch_worker_file(files, identity, file_id, "worker-1")
            assert stream.read() == b"private-original"
    assert (await worker.snapshot("api", ids[1]))["caseRun"]["requestTemplate"][
        "bodyType"
    ] == "multipart"
    await stop_run("api-collection", canceled_id, "owner", session, cases, runs, None)
    await worker.complete(
        "api", ids[0], WorkerTaskEventRequest(workerId="worker-1", status="error")
    )
    stopped = await stop_run("api-case", single_id, "owner", session, cases, runs, None)
    assert stopped["status"] == "stopping"
    await sweep()
    assert (await files.get(file_id)).status == "attached"
    await worker.complete(
        "api", ids[1], WorkerTaskEventRequest(workerId="worker-1", status="failed")
    )
    await sweep()
    with pytest.raises(AppError):
        await files.get(file_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("binding", ["retained", "missing", "changed"])
async def test_legacy_collection_files_require_frozen_bindings_and_report_requeue(files, binding):
    from dataclasses import replace

    from fastapi import Depends
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from testing_agent.api.deps import get_current_user_id, get_file_service
    from testing_agent.app import create_app
    from testing_agent.core.config import get_settings
    from testing_agent.db.session import get_session
    from testing_agent.services.stored_file import StoredFileService

    session = files.session
    await api_scope(session)
    cases = ApiCaseService(ApiCaseRepository(session), files=files)
    runs = ApiCollectionRunService(ApiCollectionRunRepository(session))
    original = await completed_upload(files, b"original", "original.bin")
    case = await cases.create("owner", "c", case_body(files=[file_ref("file", original.file_id)]))
    previous = await cases.create("owner", "c", case_body(name="previous", body_type="json"))
    later = await cases.create("owner", "c", case_body(name="later", body_type="json"))
    output = await runs.run("owner", "c", RunApiCollectionRequest(environment_id="env"))
    run_id = output["collectionRunId"]
    run = await runs.repository.get_run(run_id)
    task = await collection_task(files, run_id)
    items = {item.case_id: item for item in await runs.repository.list_items(run_id)}
    item = items[case["caseId"]]

    run.private_payload = None
    item.status = "running"
    items[previous["caseId"]].status = "success"
    if binding == "missing":
        item.files_snapshot = None
    saved_files = item.files_snapshot
    await session.commit()
    file_id = original.file_id
    if binding == "changed":
        current = await completed_upload(files, b"current", "current.bin")
        file_id = current.file_id
        await cases.update("owner", case["caseId"], {"files": [file_ref("file", file_id)]})

    app = create_app()
    sessions = async_sessionmaker(session.bind, expire_on_commit=False)

    async def request_session():
        async with sessions() as value:
            yield value

    async def file_service(value=Depends(get_session)):
        return StoredFileService(value, files.settings, files.storage)

    settings = replace(get_settings(), worker_key="isolated-api-file-test-worker-token")
    app.dependency_overrides[get_session] = request_session
    app.dependency_overrides[get_file_service] = file_service
    app.dependency_overrides[get_current_user_id] = lambda: "owner"
    app.dependency_overrides[get_settings] = lambda: settings
    root = f"/internal/api-worker/tasks/{task.task_id}"
    headers = {"X-Worker-Token": settings.worker_key}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        claim = await client.post(
            "/internal/api-worker/tasks/claim", headers=headers, json={"workerId": "worker-1"}
        )
        assert claim.status_code == 200 and claim.json()["data"]["taskId"] == task.task_id
        download = await client.get(f"{root}/files/{file_id}?workerId=worker-1", headers=headers)
        snapshot = await client.get(f"{root}/snapshot", headers=headers)
        report_url = f"/v1/api-collection-runs/{run_id}/report"
        before_start = (await client.get(report_url)).json()["data"]
        assert before_start["status"] == "queued" and before_start["errorMessage"] == ""
        await session.refresh(run)
        assert run.private_payload is None
        started = await client.post(
            f"{root}/started", headers=headers, json={"workerId": "worker-1", "runId": run_id}
        )
        if binding == "retained":
            assert download.status_code == 200 and download.content == b"original"
            assert snapshot.status_code == 200, snapshot.text
            assert started.status_code == 200, started.text
            frozen = await client.get(f"{root}/snapshot", headers=headers)
            assert frozen.status_code == 200, frozen.text
            entries = frozen.json()["data"]["collectionRun"]["items"]
            case_run = next(
                entry["caseRun"] for entry in entries if entry["itemId"] == item.item_id
            )
            assert case_run["requestTemplate"]["files"] == saved_files
        else:
            assert download.status_code == 404
            assert snapshot.status_code == 409
            assert started.status_code == 409
            # The Worker may echo a body-free exception when reporting completion.
            replay = await client.post(
                f"{root}/completed",
                headers=headers,
                json={
                    "workerId": "worker-1",
                    "runId": run_id,
                    "status": "error",
                    "errorMessage": "control plane request failed",
                },
            )
            assert replay.status_code == 200 and replay.json()["data"]["status"] == "failed"
            report = await client.get(report_url)
            assert report.status_code == 200, report.text
            body = report.json()["data"]
            assert "请重新发起运行" in body["errorMessage"]
            assert (
                body["status"],
                body["successCount"],
                body["errorCount"],
                body["skippedCount"],
            ) == ("failed", 1, 1, 1)
            result = {entry["caseId"]: entry for entry in body["items"]}
            assert result[case["caseId"]]["status"] == "error"
            assert result[later["caseId"]]["status"] == "skipped"
            assert result[previous["caseId"]]["status"] == "success"
            for case_id in (case["caseId"], later["caseId"]):
                assert result[case_id]["finishedAt"]
                assert result[case_id]["errorMessage"] == body["errorMessage"]

    await session.refresh(run)
    await session.refresh(item)
    assert bool(run.private_payload) == (binding == "retained")
    assert item.files_snapshot == saved_files
