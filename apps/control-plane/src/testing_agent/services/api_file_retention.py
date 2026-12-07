"""Find active execution dependencies for detached API case files."""

# transaction-bound: the collector locks the candidate rows before checking snapshots.
from collections.abc import Sequence

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.enums import RUN_ACTIVE_STATUSES, RunStatus
from testing_agent.core.errors import AppError, ErrForbidden
from testing_agent.models.api_case_run import ApiCaseRun
from testing_agent.models.api_collection_run import ApiCollectionRun, ApiCollectionRunItem
from testing_agent.models.stored_file import StoredFile
from testing_agent.models.worker_task import WorkerTask
from testing_agent.services.api_request_render import bound_file_ids
from testing_agent.services.execution_secrets import private_payload


async def active_api_file_ids(session: AsyncSession, rows: Sequence[StoredFile]) -> set[str]:
    """Resolve live, frozen references for the private files locked by the collector."""
    owners = {
        (row.project_id, row.resource_id)
        for row in rows
        if row.status == "attached" and row.purpose == "api_case_file"
    }
    if not owners:
        return set()
    statuses = RUN_ACTIVE_STATUSES | {RunStatus.STOPPING.value}
    collections = await session.execute(
        select(
            ApiCollectionRun.project_id,
            ApiCollectionRunItem.case_id,
            ApiCollectionRunItem.files_snapshot,
        )
        .join(
            ApiCollectionRun,
            ApiCollectionRun.collection_run_id == ApiCollectionRunItem.collection_run_id,
        )
        .join(WorkerTask, WorkerTask.run_id == ApiCollectionRun.collection_run_id)
        .where(
            tuple_(ApiCollectionRun.project_id, ApiCollectionRunItem.case_id).in_(owners),
            WorkerTask.domain == "api",
            WorkerTask.task_type == "api_collection_run",
            WorkerTask.status.in_(statuses),
            ApiCollectionRunItem.files_snapshot.is_not(None),
        )
    )
    retained = {
        (project, case, file_id)
        for project, case, snapshot in collections
        for file_id in bound_file_ids(snapshot)
    }
    singles = await session.execute(
        select(
            ApiCaseRun.project_id,
            ApiCaseRun.case_id,
            ApiCaseRun.request_snapshot_json,
            ApiCaseRun.private_payload,
        )
        .join(WorkerTask, WorkerTask.run_id == ApiCaseRun.run_id)
        .where(
            tuple_(ApiCaseRun.project_id, ApiCaseRun.case_id).in_(owners),
            WorkerTask.domain == "api",
            WorkerTask.task_type == "api_case_debug",
            WorkerTask.status.in_(statuses),
        )
    )
    for run in singles:
        try:
            snapshot = (
                private_payload(run).get("request_snapshot_json") or run.request_snapshot_json
            )
        except AppError as exc:
            if exc.code != ErrForbidden.code:
                raise
            # A request that the Worker cannot decrypt cannot use a file.
            continue
        if isinstance(snapshot, dict):
            retained.update(
                (run.project_id, run.case_id, file_id)
                for file_id in bound_file_ids(snapshot.get("files"))
            )
    return {
        row.file_id for row in rows if (row.project_id, row.resource_id, row.file_id) in retained
    }
