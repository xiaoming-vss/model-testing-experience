import pytest
from botocore.exceptions import EndpointConnectionError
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
from support.perf_data_cases import YAML_WITH_FILE
from support.stored_files import files as files
from support.stored_files import longtext_sqlite as longtext_sqlite
from support.stored_files import upload

from testing_agent.core.errors import AppError, ErrWorkerLeaseLost
from testing_agent.models.api_collection_run import ApiCollectionRun, ApiCollectionRunItem
from testing_agent.models.api_environment import ApiEnvironment
from testing_agent.models.api_environment_var import ApiEnvironmentVar
from testing_agent.models.ui_test_suite import UiTestSuite
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.api_case import ApiCaseRepository
from testing_agent.repositories.api_collection_run import ApiCollectionRunRepository
from testing_agent.repositories.perf_case import PerfCaseRepository
from testing_agent.repositories.ui_test_case import UiTestCaseRepository
from testing_agent.repositories.ui_test_case_run import UiTestCaseRunRepository
from testing_agent.schemas.api_run import RunApiCaseRequest, RunApiCollectionRequest
from testing_agent.schemas.perf_case import PerfCaseCreate, PerfCaseUpdate
from testing_agent.schemas.test_data import TestDataPublication as Publication
from testing_agent.schemas.ui_run import DebugRunUiCaseRequest
from testing_agent.schemas.ui_test_case import UiCaseRequest
from testing_agent.services.api_case import ApiCaseService
from testing_agent.services.api_collection_run import ApiCollectionRunService
from testing_agent.services.execution_secrets import protect_run
from testing_agent.services.perf_case import PerfCaseService
from testing_agent.services.test_data import TestDataService as DataLibrary
from testing_agent.services.ui_test_case import UiTestCaseService
from testing_agent.services.ui_test_case_run import UiTestCaseRunService
from testing_agent.services.ui_worker_files import download_ui_upload
from testing_agent.services.worker import build_snapshot


async def publish(files, body, asset_id=None, filename="users.csv"):
    row, _ = await upload(files, body, filename, "test_data")
    await files.complete("owner", row.file_id)
    return await DataLibrary(files).publish(
        "owner", "p", Publication(file_id=row.file_id, asset_id=asset_id)
    )


@pytest.mark.asyncio
async def test_publication_exposes_only_verified_project_versions(files):
    service = DataLibrary(files)
    row, _ = await upload(files, b"sample", "users.csv", "test_data")
    request = Publication(file_id=row.file_id)
    with pytest.raises(AppError):
        await service.publish("owner", "p", request)
    await files.session.rollback()
    assert (await service.list("owner", "p", "", 1, 30))["total"] == 0
    await files.complete("owner", request.file_id)
    with pytest.raises(AppError):
        await files.download("owner", request.file_id)
    with pytest.raises(AppError):
        await service.publish("viewer", "p", request)
    first = await service.publish("owner", "p", request)
    assert await service.publish("owner", "p", request) == first
    second = await publish(files, b"next", first["assetId"])
    assert second["version"]["number"] == 2
    assert (await service.list("viewer", "p", "USERS", 1, 30))["items"][0]["latest"]["number"] == 2
    assert (await service.list("owner", "p", "%", 1, 30))["total"] == 0
    assert (await service.list("owner", "q", "", 1, 30))["total"] == 0
    with pytest.raises(AppError):
        await service.detail("owner", "q", first["assetId"])
    with pytest.raises(AppError):
        await service.list("viewer", "q", "", 1, 30)
    assert (await files.download("viewer", request.file_id))["filename"] == "users.csv"


@pytest.mark.asyncio
async def test_only_readable_sealed_objects_can_be_published(files, monkeypatch):
    service = DataLibrary(files)
    first = await publish(files, b"v1")
    row, _ = await upload(files, b"v2", "users.csv", "test_data")
    request = Publication(file_id=row.file_id, asset_id=first["assetId"])
    await files.complete("owner", request.file_id)
    row = await files.get(request.file_id)
    key = {"Bucket": row.bucket, "Key": row.object_key}
    files.storage.client.delete_object(**key)
    with pytest.raises(AppError) as missing:
        await service.publish("owner", "p", request)
    assert missing.value.http_code == 409
    await files.session.rollback()
    files.storage.client.put_object(**key, Body=b"v2")
    with monkeypatch.context() as failed_storage:

        def unavailable(*_args):
            raise EndpointConnectionError(endpoint_url="http://isolated.example.test")

        failed_storage.setattr(files.storage, "sealed_object_readable", unavailable)
        with pytest.raises(AppError) as failed:
            await service.publish("owner", "p", request)
        assert failed.value.http_code == 503
    await files.session.rollback()
    assert (await service.detail("owner", "p", first["assetId"]))["latest"]["number"] == 1
    assert (await files.get(request.file_id)).status == "ready"
    second = await service.publish("owner", "p", request)
    assert second["version"]["number"] == 2
    assert await service.publish("owner", "p", request) == second


@pytest.mark.asyncio
async def test_perf_selection_rebinds_original_source_without_replacing_other_assets(files):
    first = await publish(files, b"name\nv1\n")
    renamed = await publish(files, b"name\nv2\n", first["assetId"], "users-renamed.csv")
    independent = await publish(files, b"name\nother\n")
    first_id, renamed_id = first["version"]["fileId"], renamed["version"]["fileId"]
    perf = PerfCaseService(PerfCaseRepository(files.session), files=files)
    # The previous editor could associate the renamed version at an unused script filename.
    case = await perf.create(
        "owner",
        "p",
        PerfCaseCreate(name="alias", yaml=YAML_WITH_FILE, data_file_ids=[first_id, renamed_id]),
    )
    changed = await perf.update("owner", case["caseId"], PerfCaseUpdate(testDataFileId=renamed_id))
    (selected,) = changed["dataFiles"]
    assert selected["fileId"] == renamed_id and selected["testDataVersion"] == 2
    assert (selected["filename"], selected["sourceFilename"]) == ("users.csv", "users-renamed.csv")
    assert changed["yaml"] == case["yaml"]
    saved = await perf.update("owner", case["caseId"], PerfCaseUpdate(dataFileIds=[renamed_id]))
    assert saved["dataFiles"] == changed["dataFiles"]
    with pytest.raises(AppError, match="同名关联"):
        await perf.update(
            "owner", case["caseId"], PerfCaseUpdate(testDataFileId=independent["version"]["fileId"])
        )
    await files.session.rollback()


@pytest.mark.asyncio
async def test_three_saved_references_and_queued_upload_snapshots_keep_version(files):
    session = files.session
    await api_scope(session)
    session.add_all(
        [
            UiTestSuite(suite_id="ui", name="upload", project_id="p"),
            UiTestSuite(suite_id="ui-q", name="upload", project_id="q"),
            ApiEnvironment(
                environment_id="ui-env",
                name="ui",
                kind="ui",
                project_id="p",
                base_url="https://ui.example.test",
            ),
        ]
    )
    await session.commit()
    first = await publish(files, b"name\nv1\n")
    first_id = first["version"]["fileId"]
    library = DataLibrary(files)
    api = ApiCaseService(ApiCaseRepository(session), files=files)
    api_case = await api.create("owner", "c", case_body(files=[file_ref("file", first_id)]))
    with pytest.raises(AppError):
        await api.create("owner", "cq", case_body(files=[file_ref("file", first_id)]))
    await session.rollback()
    ui = UiTestCaseService(UiTestCaseRepository(session))
    ui_body = UiCaseRequest(
        name="upload",
        stepsJson=[
            {
                "keyword": "upload_file",
                "locatorType": "css",
                "locatorValue": "input[type=file]",
                "testDataFile": {"fileId": first_id, "sha256": "forged"},
            }
        ],
    )
    with pytest.raises(AppError):
        await ui.create("owner", "ui-q", ui_body)
    ui_case = await ui.create("owner", "ui", ui_body)
    perf = PerfCaseService(PerfCaseRepository(session), files=files)
    perf_body = PerfCaseCreate(name="upload", yaml=YAML_WITH_FILE, data_file_ids=[first_id])
    with pytest.raises(AppError):
        await perf.create("owner", "q", perf_body)
    perf_case = await perf.create("owner", "p", perf_body)
    assert api_case["files"][0]["testDataVersion"] == 1
    assert ui_case["stepsJson"][0]["testDataFile"]["sha256"] != "forged"
    assert perf_case["dataFiles"][0]["testDataVersion"] == 1

    secret = "example-private-token-890be7"
    session.add(
        ApiEnvironmentVar(
            environment_id="env",
            var_key="token",
            value=secret,
            is_secret=True,
            secret_user_id="owner",
            env_var_id="secret-1",
        )
    )
    await session.commit()
    await api.update(
        "owner", api_case["caseId"], {"headersJson": {"Authorization": "Bearer {{token}}"}}
    )
    api_runs = ApiCollectionRunService(ApiCollectionRunRepository(session))
    batch = await api_runs.run("owner", "c", RunApiCollectionRequest(environment_id="env"))
    stored = await session.scalar(
        select(ApiCollectionRun).where(
            ApiCollectionRun.collection_run_id == batch["collectionRunId"]
        )
    )
    assert stored.private_payload.startswith("enc:v1:") and secret not in stored.private_payload
    assert secret not in str(await api_runs.report("owner", batch["collectionRunId"]))
    ui_run = await UiTestCaseRunService(UiTestCaseRunRepository(session)).debug_run_case(
        "owner", ui_case["caseId"], DebugRunUiCaseRequest(environmentId="ui-env")
    )
    ui_task = await session.scalar(select(WorkerTask).where(WorkerTask.run_id == ui_run["runId"]))
    assert ui_run["testDataFiles"] == [{"stepNumber": 1, "version": 1, "filename": "users.csv"}]
    await start_task(files, ui_task)
    second = await publish(files, b"name\nv2\n", first["assetId"])
    second_id = second["version"]["fileId"]
    detail = await library.detail("owner", "p", first["assetId"])
    assert {ref["domain"]: ref["version"] for ref in detail["references"]} == {
        "api": 1,
        "ui": 1,
        "perf": 1,
    }
    await api.update(
        "owner",
        api_case["caseId"],
        {
            "bodyType": "json",
            "bodyJson": {"remark": "new"},
            "method": "PUT",
            "urlTemplate": "/changed",
            "files": [],
        },
    )
    batch_task = await collection_task(files, batch["collectionRunId"])
    await start_task(files, batch_task)
    request = (await build_snapshot(session, "api", batch_task))["collectionRun"]["items"][0][
        "caseRun"
    ]
    template = request["requestTemplate"]
    assert (template["method"], template["urlTemplate"], template["bodyType"]) == (
        "POST",
        "/upload",
        "multipart",
    )
    assert template["bodyJson"] == '{"remark":"hello"}'
    assert template["headersJson"] == '{"Authorization":"Bearer {{token}}"}'
    assert template["files"][0]["fileId"] == first_id
    assert (
        request["request"]["headersJson"]
        == '{"Authorization":"Bearer example-private-token-890be7"}'
    )
    _, old_body = await fetch_worker_file(files, batch_task.task_id, first_id, "worker-1")
    assert old_body.read() == b"name\nv1\n"
    with pytest.raises(AppError):
        await fetch_worker_file(files, batch_task.task_id, second_id, "worker-1")
    # An already-started legacy item missing its request cannot substitute
    # the edited live request, even when the edited case is file-free.
    protect_run(stored, [], executor_inputs={"collection_requests": {}})
    redaction_only = stored.private_payload
    legacy_item = await session.scalar(
        select(ApiCollectionRunItem).where(
            ApiCollectionRunItem.collection_run_id == batch["collectionRunId"]
        )
    )
    legacy_item.files_snapshot = None
    await session.commit()
    with pytest.raises(AppError, match="升级交接") as rejected:
        await build_snapshot(session, "api", batch_task)
    assert rejected.value.code == ErrWorkerLeaseLost.code
    assert stored.private_payload == redaction_only
    assert legacy_item.files_snapshot is None
    with pytest.raises(AppError):
        await fetch_worker_file(files, batch_task.task_id, first_id, "worker-1")
    _, ui_bytes = await download_ui_upload(files, ui_task.task_id, first_id, "worker-1")
    assert ui_bytes.read() == b"name\nv1\n"
    with pytest.raises(AppError):
        await download_ui_upload(files, ui_task.task_id, first_id, "wrong-worker")
    with pytest.raises(AppError):
        await download_ui_upload(files, ui_task.task_id, second_id, "worker-1")
    await api.update(
        "owner",
        api_case["caseId"],
        {"bodyType": "multipart", "files": [file_ref("file", second_id)]},
    )
    new_run = await api.run("owner", api_case["caseId"], RunApiCaseRequest(environment_id="env"))
    new_task = await single_task(files, new_run["runId"])
    await start_task(files, new_task)
    _, new_body = await fetch_worker_file(files, new_task.task_id, second_id, "worker-1")
    assert new_body.read() == b"name\nv2\n"
    latest = await library.detail("owner", "p", first["assetId"])
    assert {ref["domain"]: ref["version"] for ref in latest["references"]} == {
        "api": 2,
        "ui": 1,
        "perf": 1,
    }
