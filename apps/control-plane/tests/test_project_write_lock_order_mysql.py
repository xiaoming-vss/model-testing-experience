"""Exercise project write lock order on an explicitly disposable MySQL database."""

import asyncio
from datetime import timedelta
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select, text
from support.function_case_library import make_requirement, make_sprint
from support.generation import generation_services
from support.mysql_initialization import mysql as mysql
from support.mysql_initialization import wait_for_lock_wait
from support.order_api import entries_of, make_order, seed_case
from support.project_api import account, project
from support.project_api import concurrency_api as concurrency_api

from testing_agent.api.deps_projects import get_requirement_service
from testing_agent.api.deps_testing import get_test_order_entry_service
from testing_agent.core.config import get_settings
from testing_agent.core.object_storage import ObjectStorageSettings
from testing_agent.core.utc import naive_utcnow
from testing_agent.models.file_verification import FileVerification
from testing_agent.models.stored_file import StoredFile
from testing_agent.repositories.ai_generate_task import AiGenerateTaskRepository
from testing_agent.repositories.project_access import ProjectAccessRepository
from testing_agent.schemas.requirement import UpdateRequirementRequest
from testing_agent.services.ai_task_scope import GenerationAccess
from testing_agent.services.file_verification import FileVerificationWorkflow


@pytest.mark.parametrize("concurrency_api", ["mysql"], indirect=True)
@pytest.mark.parametrize("phase", ["claim", "publish"])
def test_verification_and_project_write_share_user_first_order(concurrency_api, monkeypatch, phase):
    api = concurrency_api
    owner, headers = account(api, "file-lock-owner")
    actor = owner["userId"]
    project_id = project(api, headers)
    sprint_id = make_sprint(api, headers, project_id)
    requirement_id = make_requirement(api, headers, sprint_id)
    if phase == "claim":
        order_id = make_order(api, headers, sprint_id)["orderId"]
        case_id = seed_case(api, headers, requirement_id)
        assert (
            api.post(
                f"/v1/test-orders/{order_id}/cases", headers=headers, json={"caseIds": [case_id]}
            ).status_code
            == 200
        )
        entry_id = entries_of(api, headers, order_id)["items"][0]["entryId"]

    async def race():
        sessions = api.app.state.test_sessions
        async with sessions() as upload, sessions() as writer, sessions() as observer:
            file = StoredFile(
                file_id="pending-file",
                project_id=project_id,
                uploaded_by=actor,
                filename="content.txt",
                content_type="text/plain",
                size=1,
                sha256="a" * 64,
                bucket="lock-test",
                object_key="pending/content.txt",
                staging_key="pending/staging",
                purpose="attachment",
                expires_at=naive_utcnow() + timedelta(hours=1),
            )
            upload.add(file)
            await upload.commit()

            workflow = FileVerificationWorkflow(
                upload, ObjectStorageSettings(bucket=file.bucket), Mock()
            )
            monkeypatch.setattr(
                workflow, "verify", lambda source, key: (source.size, source.sha256)
            )
            actor_locked, resume_write = asyncio.Event(), asyncio.Event()
            before_publish, resume_publish = asyncio.Event(), asyncio.Event()
            is_super_admin = ProjectAccessRepository.is_super_admin
            authorized = workflow.authorized
            authorization_calls = 0

            async def pause_writer(repo, user_id, *, for_share=False):
                admin = await is_super_admin(repo, user_id, for_share=for_share)
                if repo.session is writer and for_share:
                    actor_locked.set()
                    await resume_write.wait()
                return admin

            async def pause_publication(*args, **kwargs):
                nonlocal authorization_calls
                authorization_calls += 1
                if phase == "publish" and authorization_calls == 2:
                    before_publish.set()
                    await resume_publish.wait()
                await authorized(*args, **kwargs)

            async def write():
                if phase == "claim":
                    await get_test_order_entry_service(writer).update(
                        actor, order_id, entry_id, {"status": "passed"}
                    )
                else:
                    await get_requirement_service(writer, get_settings()).update(
                        actor, requirement_id, UpdateRequirementRequest(name="updated")
                    )

            monkeypatch.setattr(ProjectAccessRepository, "is_super_admin", pause_writer)
            monkeypatch.setattr(workflow, "authorized", pause_publication)
            connection_id = await writer.scalar(text("SELECT CONNECTION_ID()"))
            async with asyncio.timeout(10), asyncio.TaskGroup() as group:
                if phase == "publish":
                    complete = group.create_task(workflow.complete(actor, file.file_id))
                    await before_publish.wait()
                group.create_task(write())
                await actor_locked.wait()
                if phase == "claim":
                    complete = group.create_task(workflow.complete(actor, file.file_id))
                else:
                    resume_publish.set()
                await wait_for_lock_wait(observer, blocked_by=connection_id)
                resume_write.set()

            assert complete.result()["status"] == "ready"
            operation = await upload.scalar(
                select(FileVerification).where(FileVerification.file_id == file.file_id)
            )
            assert operation.state == "published"

    asyncio.run(race())
    if phase == "claim":
        assert entries_of(api, headers, order_id)["items"][0]["status"] == "passed"
    else:
        assert (
            api.get(f"/v1/requirements/{requirement_id}", headers=headers).json()["data"]["name"]
            == "updated"
        )


@pytest.mark.parametrize("concurrency_api", ["mysql"], indirect=True)
def test_report_reservation_and_generation_use_project_before_sprint(concurrency_api, monkeypatch):
    api = concurrency_api
    owner, headers = account(api, "report-lock-owner")
    actor = owner["userId"]
    project_id = project(api, headers)
    sprint_id = make_sprint(api, headers, project_id)

    async def race():
        sessions = api.app.state.test_sessions
        async with sessions() as generation, sessions() as report, sessions() as observer:
            services = generation_services(AiGenerateTaskRepository(report))
            scope = GenerationAccess(AiGenerateTaskRepository(generation))
            initial_check_done, resume_report = asyncio.Event(), asyncio.Event()
            commit = services.repository.commit

            async def pause_after_initial_permission_check():
                await commit()
                initial_check_done.set()
                await resume_report.wait()

            monkeypatch.setattr(services.repository, "commit", pause_after_initial_permission_check)
            connection_id = await generation.scalar(text("SELECT CONNECTION_ID()"))
            async with asyncio.timeout(10), asyncio.TaskGroup() as group:
                reservation = group.create_task(
                    services.reports.test_report_task_for_run(
                        project_id, {"sprintId": sprint_id}, actor
                    )
                )
                await initial_check_done.wait()
                await scope.ensure_project_access(actor, project_id, action="write")
                resume_report.set()
                await wait_for_lock_wait(observer, blocked_by=connection_id)
                await scope.ensure_sprint_access(actor, sprint_id, action="write")
                await generation.commit()

            assert reservation.result().sprint_id == sprint_id

    asyncio.run(race())


@pytest.mark.parametrize("concurrency_api", ["mysql"], indirect=True)
def test_requirement_patch_and_legacy_design_rejection_lock_parents_first(
    concurrency_api, monkeypatch
):
    api = concurrency_api
    owner, headers = account(api, "design-lock-owner")
    project_id = project(api, headers)
    sprint_id = make_sprint(api, headers, project_id)
    requirement_id = make_requirement(api, headers, sprint_id)
    url = f"/v1/requirements/{requirement_id}"
    configuration = api.post(f"{url}/design/function/configuration", headers=headers, json={})
    assert configuration.status_code == 200, configuration.text
    body = {
        "taskId": configuration.json()["data"]["taskId"],
        "requestId": str(uuid4()),
        "connectionId": "unused",
    }

    async def race():
        sessions = api.app.state.test_sessions
        transport = httpx.ASGITransport(app=api.app, raise_app_exceptions=False)
        async with (
            sessions() as writer,
            sessions() as observer,
            httpx.AsyncClient(transport=transport, base_url="http://local.test") as client,
        ):
            service = get_requirement_service(writer, get_settings())
            project_locked, resume_patch = asyncio.Event(), asyncio.Event()
            lock_write_access = service.sprints.lock_write_access

            async def pause_after_project_lock(*args):
                sprint = await lock_write_access(*args)
                project_locked.set()
                await resume_patch.wait()
                return sprint

            monkeypatch.setattr(service.sprints, "lock_write_access", pause_after_project_lock)
            connection_id = await writer.scalar(text("SELECT CONNECTION_ID()"))
            async with asyncio.timeout(10), asyncio.TaskGroup() as group:
                update = group.create_task(
                    service.update(
                        owner["userId"],
                        requirement_id,
                        UpdateRequirementRequest(
                            name="updated",
                        ),
                    )
                )
                await project_locked.wait()
                rejected = group.create_task(
                    client.post(f"{url}/design/function/run", headers=headers, json=body)
                )
                await wait_for_lock_wait(observer, blocked_by=connection_id)
                resume_patch.set()

            assert update.result()["name"] == "updated"
            response = rejected.result()
            assert response.status_code == 400, response.text
            assert "请在需求生成链中启动独立阶段" in response.json()["message"]

    asyncio.run(race())
