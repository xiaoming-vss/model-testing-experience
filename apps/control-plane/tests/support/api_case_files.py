"""Construct real API file cases and task leases for storage regressions."""

from datetime import timedelta

from sqlalchemy import select

from testing_agent.core.utc import naive_utcnow
from testing_agent.models.api_collection import ApiCollection
from testing_agent.models.api_environment import ApiEnvironment
from testing_agent.models.worker_task import WorkerTask
from testing_agent.schemas.api_case import ApiCaseRequest
from testing_agent.services.api_worker_files import ApiWorkerFileService


async def fetch_worker_file(files, task_id, file_id, worker_id):
    service = ApiWorkerFileService(files.session, files)
    return await service.task_file(task_id, file_id, worker_id)


async def api_scope(session):
    session.add_all(
        [
            ApiCollection(collection_id="c", project_id="p", name="c"),
            ApiCollection(collection_id="cq", project_id="q", name="cq"),
            ApiEnvironment(
                environment_id="env",
                project_id="p",
                kind="api",
                name="env",
                base_url="https://api.example.test",
            ),
            ApiEnvironment(
                environment_id="env-q",
                project_id="q",
                kind="api",
                name="env-q",
                base_url="https://api.example.test",
            ),
        ]
    )
    await session.commit()


def case_body(**overrides):
    data = {
        "name": "上传文件",
        "method": "POST",
        "url_template": "/upload",
        "headers_json": {"Content-Type": "multipart/form-data", "X-Trace": "1"},
        "body_type": "multipart",
        "body_json": {"remark": "hello"},
    }
    data.update(overrides)
    return ApiCaseRequest(**data)


def file_ref(field: str, file_id: str) -> dict[str, str]:
    return {"field": field, "fileId": file_id}


async def single_task(files, run_id: str) -> WorkerTask:
    return await files.session.scalar(
        select(WorkerTask).where(
            WorkerTask.domain == "api",
            WorkerTask.task_type == "api_case_debug",
            WorkerTask.run_id == run_id,
        )
    )


async def collection_task(files, run_id: str) -> WorkerTask:
    return await files.session.scalar(
        select(WorkerTask).where(
            WorkerTask.domain == "api",
            WorkerTask.task_type == "api_collection_run",
            WorkerTask.run_id == run_id,
        )
    )


async def start_task(files, task: WorkerTask, worker_id="worker-1") -> None:
    task.status = "running"
    task.worker_id = worker_id
    task.lease_expires_at = naive_utcnow() + timedelta(minutes=5)
    await files.session.commit()
