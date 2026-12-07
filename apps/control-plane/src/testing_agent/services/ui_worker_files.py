"""Deliver verified test data for the upload steps frozen in a UI task."""

import asyncio
from typing import Any

from testing_agent.core.errors import ErrNotFound
from testing_agent.models.stored_file import StoredFile
from testing_agent.repositories.ui_test_case_run import UiTestCaseRunRepository
from testing_agent.services.stored_file import StoredFileService
from testing_agent.services.test_data import is_shared_file, metadata_matches
from testing_agent.services.worker import find_task
from testing_agent.services.worker_authorization import authorize_execution
from testing_agent.services.worker_domains.guard import ensure_worker_match


async def download_ui_upload(
    files: StoredFileService, task_id: str, file_id: str, worker_id: str
) -> tuple[StoredFile, Any]:
    session = files.session
    task = await find_task(session, "ui", task_id)
    authority = await authorize_execution(session, task)
    ensure_worker_match(task, worker_id)
    row = await files.get(file_id)
    if not is_shared_file(row, authority.project_id):
        raise ErrNotFound()
    if task.task_type == "case_debug":
        snapshots = [authority.run.snapshot_json]
    elif task.task_type == "suite_run":
        items = await UiTestCaseRunRepository(session).list_suite_items(task.run_id)
        snapshots = [item.snapshot_json for item in items]
    else:
        raise ErrNotFound()
    for snapshot in snapshots:
        case = snapshot.get("case") if isinstance(snapshot, dict) else None
        for step in (case.get("stepsJson") or []) if isinstance(case, dict) else []:
            if (
                not isinstance(step, dict)
                or step.get("keyword") != "upload_file"
                or step.get("enabled") is False
            ):
                continue
            metadata = step.get("testDataFile")
            if isinstance(metadata, dict) and metadata_matches(row, metadata):
                body = await asyncio.to_thread(files.storage.get_object, row.object_key)
                await session.commit()
                return row, body["Body"]
    raise ErrNotFound()
