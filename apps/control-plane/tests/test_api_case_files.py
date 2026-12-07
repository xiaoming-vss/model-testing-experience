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
from testing_agent.models.api_collection_run import ApiCollectionRun, ApiCollectionRunItem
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
    legacy_id = (await runs.run("owner", "c", previous))["collectionRunId"]
    legacy_run = await session.scalar(
        select(ApiCollectionRun).where(ApiCollectionRun.collection_run_id == legacy_id)
    )
    legacy_item = await session.scalar(
        select(ApiCollectionRunItem).where(ApiCollectionRunItem.collection_run_id == legacy_id)
    )
    legacy_run.private_payload = legacy_item.files_snapshot = None
    single_id = (await cases.run("owner", case_id, RunApiCaseRequest(environment_id="env")))[
        "runId"
    ]
    single = await single_task(files, single_id)
    legacy = await collection_task(files, legacy_id)
    await start_task(files, legacy)
    await start_task(files, single)
    snapshot = await worker.snapshot("api", legacy.task_id)
    saved = snapshot["collectionRun"]["items"][0]["caseRun"]["requestTemplate"]
    assert saved["files"][0]["fileId"] == file_id
    ids = (legacy.task_id, single.task_id)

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
