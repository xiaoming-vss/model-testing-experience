"""Use real MySQL row waits for integration paths sharing the upload actor."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy import select, text
from support.function_case_library import make_requirement, make_sprint
from support.integration_jobs import claim, submission
from support.mysql_initialization import mysql as mysql
from support.mysql_initialization import wait_for_lock_wait
from support.order_api import seed_case
from support.project_api import account, project
from support.project_api import concurrency_api as concurrency_api

from testing_agent.api.deps_integration import (
    build_integration_bug_service,
    get_integration_connection_service,
    get_shared_service,
)
from testing_agent.core.config import IntegrationExecutionSettings, get_settings
from testing_agent.core.object_storage import ObjectStorageSettings
from testing_agent.core.utc import naive_utcnow
from testing_agent.models.bug import Bug
from testing_agent.models.function_test_case import FunctionTestCase
from testing_agent.models.integration_connection import IntegrationConnection
from testing_agent.models.integration_job import IntegrationJob
from testing_agent.models.resource_binding import ResourceBinding
from testing_agent.models.shared_service import ServiceAuthorization, SharedService
from testing_agent.models.stored_file import StoredFile
from testing_agent.models.user import User
from testing_agent.repositories.function_test_case import FunctionTestCaseRepository
from testing_agent.repositories.integration_job import IntegrationJobRepository
from testing_agent.schemas.integration_job import IntegrationWorkerIdentity
from testing_agent.schemas.shared_service import PersonalAuthorizationRequest
from testing_agent.services.file_verification import FileVerificationWorkflow
from testing_agent.services.function_case_push_flow import (
    CasePushScope,
    FunctionCasePushFlow,
    export_payload,
)
from testing_agent.services.integration_credentials import IntegrationCredentialCipher
from testing_agent.services.integration_job import IntegrationJobService, no_change
from testing_agent.services.personal_credentials import PersonalCredentialAccess
from testing_agent.services.service_instance import instance_key
from testing_agent.services.zentao_mcp import ZentaoMcpConnection


@pytest.mark.parametrize("concurrency_api", ["mysql"], indirect=True)
@pytest.mark.parametrize("operation", ["claim", "access", "case_push", "claim_scan", "authorize"])
def test_integration_and_file_verification_lock_same_actor_first(
    concurrency_api, monkeypatch, operation
):
    api = concurrency_api
    owner, headers = account(api, "integration-lock-owner")
    actor = owner["userId"]
    other_actor = account(api, "older-actor")[0]["userId"] if operation == "claim_scan" else ""
    project_id = project(api, headers)
    sprint_id = make_sprint(api, headers, project_id)
    requirement_id = make_requirement(api, headers, sprint_id)
    case_id = (
        seed_case(
            api,
            headers,
            requirement_id,
            content={
                "preconditions": [],
                "steps": [{"action": "Open the page", "expected": "Page displayed"}],
            },
        )
        if operation == "case_push"
        else ""
    )
    settings = replace(
        get_settings(),
        integration_execution=IntegrationExecutionSettings(
            enabled=True, all_projects=True, runtime_generation="lock-order"
        ),
    )
    cipher = IntegrationCredentialCipher(settings.integration_key)
    endpoint, instance = "https://mcp.test", "https://zentao.test"

    async def race():
        sessions = api.app.state.test_sessions
        async with sessions() as upload, sessions() as writer, sessions() as observer:
            upload.add_all(
                [
                    StoredFile(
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
                    ),
                    Bug(
                        bug_id="bug",
                        project_id=project_id,
                        bug_no=1,
                        title="bug",
                        found_sprint_id=sprint_id,
                    ),
                    SharedService(
                        service_id="service",
                        project_id=project_id,
                        provider="mcp",
                        template_id="zentao",
                        name="mcp",
                        base_url=endpoint,
                        zentao_instance_url=instance,
                    ),
                    IntegrationConnection(
                        connection_id="connection",
                        project_id=project_id,
                        user_id=actor,
                        provider="mcp",
                        name="own",
                        status="active",
                        secret_json={"token": cipher.encrypt("fixture-token")},
                    ),
                    ResourceBinding(
                        binding_id="binding",
                        user_id=actor,
                        provider="zentao",
                        connection_id="connection",
                        local_resource_type="project",
                        local_resource_id=project_id,
                        remote_resource_type="project",
                        remote_resource_id="11",
                        instance_url=instance,
                        instance_key=instance_key(instance),
                    ),
                ]
            )
            await upload.flush()
            if operation != "authorize":
                upload.add(
                    ServiceAuthorization(
                        service_id="service", user_id=actor, connection_id="connection"
                    )
                )
            await upload.commit()
            service = build_integration_bug_service(writer, settings)
            if operation == "claim_scan":
                stale_job = await IntegrationJobService(
                    IntegrationJobRepository(writer),
                    authorize=no_change,
                    validate_prepare=no_change,
                    apply_result=no_change,
                    runtime_generation="retired",
                ).submit(
                    submission(
                        request_id="stale-request",
                        project_id=project_id,
                        actor_user_id=other_actor,
                        bug_id="retired-job-bug",
                        service_id="service",
                        connection_id="connection",
                    )
                )
                stale_id = stale_job.job_id
            if operation == "authorize":
                monkeypatch.setattr(
                    "testing_agent.services.shared_service.discover_instance",
                    AsyncMock(return_value={"instanceUrl": instance}),
                )
                shared = get_shared_service(get_integration_connection_service(writer, settings))
            elif operation != "case_push":
                job = await service.jobs.submit(
                    submission(
                        project_id=project_id,
                        actor_user_id=actor,
                        bug_id="bug",
                        service_id="service",
                        connection_id="connection",
                    )
                )
                job_id = job.job_id
                await writer.commit()
                if operation == "access":
                    leased = (await service.claim(claim()))["job"]
                    identity = IntegrationWorkerIdentity(
                        worker_id=leased["workerId"],
                        claim_generation=leased["claimGeneration"],
                        runtime_generation=leased["runtimeGeneration"],
                    )
            else:
                case = await writer.scalar(
                    select(FunctionTestCase).where(FunctionTestCase.case_id == case_id)
                )
                scope = CasePushScope(
                    project_id,
                    case.suite_id,
                    requirement_id,
                    sprint_id,
                    ZentaoMcpConnection(
                        "connection", instance, endpoint, "fixture-token", service_id="service"
                    ),
                    {"productID": 1, "project": 11, "execution": 22, "story": 33, "module": 0},
                )
                payload = export_payload(case, scope.target)
                flow = FunctionCasePushFlow(
                    FunctionTestCaseRepository(writer), PersonalCredentialAccess(cipher), settings
                )
                await writer.rollback()

            async def integrate():
                # Exercise the lock order without the local retry wrapper masking a deadlock.
                if operation == "authorize":
                    await shared.authorize(
                        actor,
                        project_id,
                        "mcp",
                        "service",
                        PersonalAuthorizationRequest(token="fixture-token"),
                    )
                    return await writer.scalar(
                        select(ServiceAuthorization.user_id).where(
                            ServiceAuthorization.service_id == "service"
                        )
                    )
                if operation == "claim":
                    return (await service.claim.__wrapped__(service, claim()))["job"]["jobId"]
                if operation == "access":
                    return (await service.access.__wrapped__(service, job_id, identity))["endpoint"]
                result = await flow.guard(actor, scope, case_id, payload)
                await writer.commit()
                return result

            connection_id = await upload.scalar(text("SELECT CONNECTION_ID()"))
            await upload.scalar(select(User.user_id).where(User.user_id == actor).with_for_update())
            workflow = FileVerificationWorkflow(
                upload, ObjectStorageSettings(bucket="lock-test"), Mock()
            )
            monkeypatch.setattr(
                workflow, "verify", lambda source, key: (source.size, source.sha256)
            )
            if operation == "claim_scan":
                # A canceled first candidate holds the project. A busy later actor
                # must not turn that claim scan back into a project-before-user wait.
                result = await asyncio.wait_for(service.claim(claim(request="scan")), timeout=5)
                assert result["job"] is None
                stale = await writer.scalar(
                    select(IntegrationJob).where(IntegrationJob.job_id == stale_id)
                )
                assert stale.status == "canceled"
                assert (await workflow.complete(actor, "pending-file"))["status"] == "ready"
                claimed = (await service.claim(claim(request="retry")))["job"]
                assert claimed["jobId"] == job_id
                return
            async with asyncio.timeout(10), asyncio.TaskGroup() as group:
                request = group.create_task(integrate())
                await wait_for_lock_wait(observer, blocked_by=connection_id)
                assert (await workflow.complete(actor, "pending-file"))["status"] == "ready"
            expected = {
                "authorize": actor,
                "case_push": ("", ""),
                "access": endpoint,
            }.get(operation)
            if operation == "claim":
                expected = job_id
            assert request.result() == expected

    asyncio.run(race())
