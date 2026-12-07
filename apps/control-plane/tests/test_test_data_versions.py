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
from support.perf_data_cases import YAML_WITH_FILE
from support.stored_files import files as files
from support.stored_files import longtext_sqlite as longtext_sqlite
from support.stored_files import upload

from testing_agent.core.errors import AppError
from testing_agent.models.api_environment import ApiEnvironment
from testing_agent.models.ui_test_suite import UiTestSuite
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.api_case import ApiCaseRepository
from testing_agent.repositories.api_collection_run import ApiCollectionRunRepository
from testing_agent.repositories.perf_case import PerfCaseRepository
from testing_agent.repositories.ui_test_case import UiTestCaseRepository
from testing_agent.repositories.ui_test_case_run import UiTestCaseRunRepository
from testing_agent.schemas.api_run import RunApiCaseRequest, RunApiCollectionRequest
from testing_agent.schemas.perf_case import PerfCaseCreate
from testing_agent.schemas.test_data import TestDataPublication as Publication
from testing_agent.schemas.ui_run import DebugRunUiCaseRequest
from testing_agent.schemas.ui_test_case import UiCaseRequest
from testing_agent.services.api_case import ApiCaseService
from testing_agent.services.api_collection_run import ApiCollectionRunService
from testing_agent.services.perf_case import PerfCaseService
from testing_agent.services.test_data import TestDataService as DataLibrary
from testing_agent.services.ui_test_case import UiTestCaseService
from testing_agent.services.ui_test_case_run import UiTestCaseRunService
from testing_agent.services.ui_worker_files import download_ui_upload
from testing_agent.services.worker import build_snapshot


async def publish(files, body, asset_id=None):
    row, _ = await upload(files, body, "users.csv", "test_data")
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

    api_runs = ApiCollectionRunService(ApiCollectionRunRepository(session))
    batch = await api_runs.run("owner", "c", RunApiCollectionRequest(environment_id="env"))
    ui_run = await UiTestCaseRunService(UiTestCaseRunRepository(session)).debug_run_case(
        "owner", ui_case["caseId"], DebugRunUiCaseRequest(environmentId="ui-env")
    )
    ui_task = await session.scalar(select(WorkerTask).where(WorkerTask.run_id == ui_run["runId"]))
    await start_task(files, ui_task)
    second = await publish(files, b"name\nv2\n", first["assetId"])
    second_id = second["version"]["fileId"]
    detail = await library.detail("owner", "p", first["assetId"])
    assert {ref["domain"]: ref["version"] for ref in detail["references"]} == {
        "api": 1,
        "ui": 1,
        "perf": 1,
    }
    await api.update("owner", api_case["caseId"], {"files": [file_ref("file", second_id)]})
    batch_task = await collection_task(files, batch["collectionRunId"])
    await start_task(files, batch_task)
    request = await build_snapshot(session, "api", batch_task)
    assert (
        request["collectionRun"]["items"][0]["caseRun"]["requestTemplate"]["files"][0]["fileId"]
        == first_id
    )
    _, old_body = await fetch_worker_file(files, batch_task.task_id, first_id, "worker-1")
    assert old_body.read() == b"name\nv1\n"
    with pytest.raises(AppError):
        await fetch_worker_file(files, batch_task.task_id, second_id, "worker-1")
    _, ui_bytes = await download_ui_upload(files, ui_task.task_id, first_id, "worker-1")
    assert ui_bytes.read() == b"name\nv1\n"
    with pytest.raises(AppError):
        await download_ui_upload(files, ui_task.task_id, first_id, "wrong-worker")
    with pytest.raises(AppError):
        await download_ui_upload(files, ui_task.task_id, second_id, "worker-1")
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
