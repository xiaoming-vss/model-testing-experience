"""Authorize and stream frozen API case files to the API/UI worker."""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.errors import ErrNotFound
from testing_agent.models.api_case import ApiCase
from testing_agent.models.api_case_run import ApiCaseRun
from testing_agent.models.api_collection import ApiCollection
from testing_agent.models.api_collection_run import ApiCollectionRun, ApiCollectionRunItem
from testing_agent.models.stored_file import StoredFile
from testing_agent.services.execution_secrets import private_payload
from testing_agent.services.stored_file import StoredFileService
from testing_agent.services.test_data import is_shared_file
from testing_agent.services.worker import find_task
from testing_agent.services.worker_authorization import authorize_execution
from testing_agent.services.worker_domains.guard import ensure_worker_match


def _metadata_matches(row: StoredFile, item: dict[str, Any]) -> bool:
    return (
        str(item.get("fileId") or item.get("file_id") or "") == row.file_id
        and str(item.get("filename") or "") == row.filename
        and int(item.get("size") or 0) == row.size
        and str(item.get("sha256") or "") == row.sha256
    )


def _find_file(metadata: Any, file_id: str) -> dict[str, Any] | None:
    if not isinstance(metadata, list):
        return None
    for item in metadata:
        if not isinstance(item, dict):
            continue
        if str(item.get("fileId") or item.get("file_id") or "") == file_id:
            return item
    return None


async def _single_run_metadata(
    session: AsyncSession, run: ApiCaseRun, row: StoredFile
) -> dict[str, Any]:
    if run.project_id != row.project_id or (
        not is_shared_file(row, run.project_id) and run.case_id != row.resource_id
    ):
        raise ErrNotFound()
    snapshot = private_payload(run).get("request_snapshot_json")
    if not isinstance(snapshot, dict):
        snapshot = run.request_snapshot_json or {}
    item = _find_file(snapshot.get("files"), row.file_id)
    if item is None:
        raise ErrNotFound()
    return item


async def _collection_run_metadata(
    session: AsyncSession, run: ApiCollectionRun, row: StoredFile
) -> dict[str, Any]:
    if run.project_id != row.project_id:
        raise ErrNotFound()
    if is_shared_file(row, run.project_id):
        snapshots = await session.scalars(
            select(ApiCollectionRunItem.files_snapshot).where(
                ApiCollectionRunItem.collection_run_id == run.collection_run_id
            )
        )
        for snapshot in snapshots:
            metadata = _find_file(snapshot, row.file_id)
            if metadata is not None and _metadata_matches(row, metadata):
                return metadata
        raise ErrNotFound()
    item = await session.scalar(
        select(ApiCollectionRunItem).where(
            ApiCollectionRunItem.collection_run_id == run.collection_run_id,
            ApiCollectionRunItem.case_id == row.resource_id,
        )
    )
    if item is None:
        raise ErrNotFound()
    if item.files_snapshot is not None:
        metadata = _find_file(item.files_snapshot, row.file_id)
        if metadata is None:
            raise ErrNotFound()
        return metadata
    case = await session.scalar(
        select(ApiCase)
        .join(ApiCollection, ApiCollection.collection_id == ApiCase.collection_id)
        .where(
            ApiCase.case_id == row.resource_id,
            ApiCollection.project_id == row.project_id,
        )
    )
    if case is None:
        raise ErrNotFound()
    metadata = _find_file(case.files_json, row.file_id)
    if metadata is None:
        raise ErrNotFound()
    return metadata


async def _api_task_file(
    session: AsyncSession,
    files: StoredFileService,
    task_id: str,
    file_id: str,
    worker_id: str,
) -> tuple[StoredFile, Any]:
    task = await find_task(session, "api", task_id)
    await authorize_execution(session, task)
    ensure_worker_match(task, worker_id)
    row = await files.get(file_id)
    if (
        row.status != "attached"
        or not (
            is_shared_file(row, row.project_id)
            or (row.purpose == "api_case_file" and row.resource_type == "api_case")
        )
        or not row.resource_id
    ):
        raise ErrNotFound()
    if task.task_type == "api_case_debug":
        run = await session.scalar(select(ApiCaseRun).where(ApiCaseRun.run_id == task.run_id))
        if run is None:
            raise ErrNotFound()
        metadata = await _single_run_metadata(session, run, row)
    elif task.task_type == "api_collection_run":
        run = await session.scalar(
            select(ApiCollectionRun).where(ApiCollectionRun.collection_run_id == task.run_id)
        )
        if run is None:
            raise ErrNotFound()
        metadata = await _collection_run_metadata(session, run, row)
    else:
        raise ErrNotFound()
    if not _metadata_matches(row, metadata):
        raise ErrNotFound()
    obj = await asyncio.to_thread(files.storage.get_object, row.object_key)
    await session.commit()
    return row, obj["Body"]


class ApiWorkerFileService:
    """Worker-facing API case file delivery bound to one request session."""

    def __init__(self, session: AsyncSession, files: StoredFileService) -> None:
        self.session = session
        self.files = files

    async def task_file(self, task_id: str, file_id: str, worker_id: str) -> tuple[StoredFile, Any]:
        return await _api_task_file(self.session, self.files, task_id, file_id, worker_id)
