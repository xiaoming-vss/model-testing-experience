"""API ownership normalization, Worker child execution, and historical rollback."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, select, text
from support.ai_execution import AsyncSessionAdapter  # noqa: F401
from support.ai_execution import db as db
from support.api_run_scope import run_database as run_database
from support.api_run_scope import (
    seed as seed,
)
from support.api_run_scope import (
    services as services,
)
from support.mysql_initialization import async_sessions, wait_for_lock_wait
from support.mysql_initialization import mysql as mysql
from support.worker_queue_storage import row

from testing_agent.core.errors import AppError, ErrForbidden, ErrNotFound, ErrWorkerLeaseLost
from testing_agent.models.api_assert_rule import ApiAssertRule
from testing_agent.models.api_case import ApiCase
from testing_agent.models.api_case_run import ApiCaseRun
from testing_agent.models.api_collection import ApiCollection
from testing_agent.models.api_collection_run import ApiCollectionRun, ApiCollectionRunItem
from testing_agent.models.api_environment import ApiEnvironment
from testing_agent.models.api_environment_var import ApiEnvironmentVar
from testing_agent.models.api_extract_rule import ApiExtractRule
from testing_agent.models.project_member import ProjectMember
from testing_agent.models.requirement import Requirement
from testing_agent.models.sprint_daily_metrics import SprintDailyMetrics
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.sprint_daily_metrics import SprintDailyMetricsRepository
from testing_agent.repositories.worker_task import WorkerTaskRepository
from testing_agent.schemas.api_run import RunApiCaseRequest, RunApiCollectionRequest
from testing_agent.schemas.workers import WorkerClaimRequest, WorkerTaskEventRequest
from testing_agent.services.execution_secrets import private_payload, protect_run
from testing_agent.services.test_run_stop import stop_run
from testing_agent.services.worker import find_task
from testing_agent.services.worker_authorization import revoke_executions
from testing_agent.services.worker_domains import api as api_domain
from testing_agent.services.worker_domains.events import apply_event_to_task
from testing_agent.services.worker_lease_recovery import WorkerLeaseRecovery
from testing_agent.services.worker_task import WorkerTaskService


@pytest.mark.asyncio
async def test_live_api_debug_result_is_private_but_manual_result_remains_shared(db):
    seed(db)
    db.add(ProjectMember(project_id="p1", user_id="u2", role="viewer"))
    db.commit()
    cases, _ = services(db)
    body = RunApiCaseRequest(environmentId="env")
    live = await cases.run("u1", "api-case", body, live_debug=True)
    manual = await cases.run("u1", "api-case", body)
    assert (await cases.get_run("u1", live["runId"]))["runId"] == live["runId"]
    with pytest.raises(type(ErrForbidden)):
        await cases.get_run("u2", live["runId"])
    assert (await cases.get_run("u2", manual["runId"]))["runId"] == manual["runId"]


@pytest.mark.asyncio
async def test_run_scope_snapshot_is_stable_when_requirement_moves(db):
    seed(db)
    cases, collections = services(db)
    single = await cases.run("u1", "api-case", RunApiCaseRequest(environmentId="env"))
    group = await collections.run("u1", "collection", RunApiCollectionRequest(environmentId="env"))
    assert group["projectId"] == "p1"
    assert group["requirementId"] == "req"
    assert group["sprintId"] == "s1"
    assert single["projectId"] == "p1"
    assert single["sprintId"] == "s1"
    stored = db.scalar(select(ApiCaseRun))
    stored.status = "success"
    db.commit()
    metrics = SprintDailyMetricsRepository(AsyncSessionAdapter(db))
    assert await metrics.list_latest_api_run_statuses("s1") == {"api-case": "success"}
    db.scalar(select(Requirement)).sprint_id = "s2"
    db.commit()
    # Sprint metrics stay requirement-scoped; project and run snapshots do not move.
    assert await metrics.list_latest_api_run_statuses("s1") == {}
    assert await metrics.list_latest_api_run_statuses("s2") == {"api-case": "success"}
    assert (await cases.get_run("u1", single["runId"]))["sprintId"] == "s1"
    assert (await collections.get("u1", group["collectionRunId"]))["sprintId"] == "s1"
    with pytest.raises(type(ErrForbidden)):
        await cases.get_run("u2", single["runId"])
    with pytest.raises(type(ErrForbidden)):
        await collections.report("u2", group["collectionRunId"])
    from testing_agent.services.resource_deletion import delete_resource

    adapter = AsyncSessionAdapter(db)
    for case in list(db.scalars(select(ApiCase))):
        await delete_resource(adapter, case)
    await delete_resource(adapter, db.scalar(select(ApiCollection)))
    db.commit()
    assert await metrics.list_latest_api_run_statuses("s2") == {}
    with pytest.raises(type(ErrNotFound)):
        await cases.get_run("u1", single["runId"])
    with pytest.raises(type(ErrNotFound)):
        await collections.report("u1", group["collectionRunId"])
    assert db.scalar(select(SprintDailyMetrics)).api_case_total == 11
    assert db.scalar(select(SprintDailyMetrics)).api_case_success == 9


@pytest.mark.asyncio
async def test_worker_child_run_needs_no_scope_columns_and_remains_readable(db):
    seed(db)
    cases, collections = services(db)
    group = await collections.run("u1", "collection", RunApiCollectionRequest(environmentId="env"))
    workers = WorkerTaskService(WorkerTaskRepository(AsyncSessionAdapter(db)))
    claimed = await workers.claim("api", WorkerClaimRequest(workerId="worker"))
    await workers.started("api", claimed["taskId"], WorkerTaskEventRequest(workerId="worker"))
    item = db.scalar(select(ApiCollectionRunItem))
    await workers.complete_api_collection_item(
        claimed["taskId"],
        item.item_id,
        WorkerTaskEventRequest(
            workerId="worker",
            status="success",
            request={"method": "GET"},
            response={"statusCode": 200},
        ),
    )
    await workers.complete(
        "api", claimed["taskId"], WorkerTaskEventRequest(workerId="worker", status="success")
    )
    child = await cases.get_run("u1", item.case_run_id)
    assert child["collectionId"] == "collection"
    report = await collections.report("u1", group["collectionRunId"])
    assert report["success"] and report["items"][0]["response"]["statusCode"] == 200
    assert db.scalar(select(WorkerTask)).status == "success"


@pytest.mark.asyncio
async def test_orphan_run_has_no_authorizing_scope(db):
    seed(db)
    _, collections = services(db)
    from sqlalchemy.exc import IntegrityError

    db.add(row(ApiCollectionRun, collection_run_id="orphan", collection_id="gone"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    with pytest.raises(type(ErrNotFound)):
        await collections.get("u1", "orphan")


@pytest.mark.asyncio
@pytest.mark.parametrize("run_database", ["sqlite", "mysql"], indirect=True)
async def test_api_collection_worker_uses_frozen_execution_fields_and_rules(run_database):
    db = run_database
    seed(db)
    _, collections = services(db)
    workers = WorkerTaskService(WorkerTaskRepository(AsyncSessionAdapter(db)))
    case = db.scalar(select(ApiCase))
    case.name = "original"
    case.enabled = True
    db.add_all(
        [
            ApiCase(
                case_id="another",
                collection_id="collection",
                name="another",
                order_no=9,
                method="GET",
                url_template="/another",
            ),
            ApiExtractRule(
                case_id=case.case_id,
                extract_rule_id="extract",
                name="extract",
                source="header",
                var_key="token",
                source_expr="Authorization",
            ),
            ApiAssertRule(
                case_id=case.case_id,
                assert_rule_id="assert",
                name="assert",
                assert_source="status_code",
                comparator="eq",
                expected_value="200",
            ),
        ]
    )
    db.commit()

    queries = []

    def record(_conn, _cursor, statement, *_args):
        queries.append(statement.lower())

    event.listen(db.get_bind(), "before_cursor_execute", record)
    try:
        await collections.run("u1", "collection", RunApiCollectionRequest(environmentId="env"))
        assert sum("from api_extract_rules" in sql for sql in queries) == 1
        assert sum("from api_assert_rules" in sql for sql in queries) == 1
        claimed = await workers.claim("api", WorkerClaimRequest(workerId="worker"))
        run = db.scalar(select(ApiCollectionRun))
        encrypted = run.private_payload
        case.name, case.enabled, case.url_template = "changed", False, "/changed"
        environment = db.scalar(
            select(ApiEnvironment).where(ApiEnvironment.environment_id == "env")
        )
        environment.base_url = "https://reconfigured.test"
        db.scalar(select(ApiExtractRule)).source_expr = "X-Changed"
        db.scalar(select(ApiAssertRule)).expected_value = "404"
        db.commit()

        queries.clear()
        snapshot = await workers.snapshot("api", claimed["taskId"])
        assert not any(
            f"from {table}" in sql
            for sql in queries
            for table in ("api_cases", "api_extract_rules", "api_assert_rules")
        )

    finally:
        event.remove(db.get_bind(), "before_cursor_execute", record)

    item = snapshot["collectionRun"]["items"][0]
    assert item["caseName"] == "original"
    assert item["enabled"] is True
    assert item["caseRun"]["requestTemplate"]["urlTemplate"] == "/ping"
    assert item["caseRun"]["request"]["url"] == "https://example.test/ping"
    assert item["caseRun"]["extractRules"][0]["sourceExpr"] == "Authorization"
    assert item["caseRun"]["assertRules"][0]["expectedValue"] == "200"
    assert run.private_payload == encrypted

    # Transitional snapshots keep the original HTTP request. Only fields that
    # were never frozen fall back to current metadata and rules.
    requests = private_payload(run)["collection_requests"]
    for request in requests.values():
        for key in ("case_name", "enabled", "rules"):
            request.pop(key)
    protect_run(run, [], executor_inputs={"collection_requests": requests})
    db.commit()
    encrypted = run.private_payload
    legacy = (await workers.snapshot("api", claimed["taskId"]))["collectionRun"]["items"][0]
    assert (legacy["caseName"], legacy["enabled"]) == ("changed", False)
    assert legacy["caseRun"]["request"] == item["caseRun"]["request"]
    assert legacy["caseRun"]["extractRules"][0]["sourceExpr"] == "X-Changed"
    assert legacy["caseRun"]["assertRules"][0]["expectedValue"] == "404"
    assert run.private_payload == encrypted

    run.private_payload = None
    db.commit()
    with pytest.raises(AppError) as rejected:
        await workers.snapshot("api", claimed["taskId"])
    assert rejected.value.code == ErrWorkerLeaseLost.code
    assert run.private_payload is None
    await workers.started("api", claimed["taskId"], WorkerTaskEventRequest(workerId="worker"))
    legacy = (await workers.snapshot("api", claimed["taskId"]))["collectionRun"]["items"][0]
    assert legacy["caseRun"]["request"]["url"] == "https://reconfigured.test/changed"
    assert legacy["caseRun"]["assertRules"][0]["expectedValue"] == "404"


async def _queue_collection(db, *, actor="u1"):
    cases, collections = services(db)
    await collections.run(actor, "collection", RunApiCollectionRequest(environmentId="env"))
    workers = WorkerTaskService(WorkerTaskRepository(AsyncSessionAdapter(db)))
    await workers.claim("api", WorkerClaimRequest(workerId="first"))
    task = db.scalar(select(WorkerTask))
    run = db.scalar(select(ApiCollectionRun))
    item = db.scalar(select(ApiCollectionRunItem))
    return cases, collections, workers, task, run, item


@pytest.mark.asyncio
@pytest.mark.parametrize("covered", [True, False], ids=["covered", "rotated-before-start"])
@pytest.mark.parametrize("run_database", ["sqlite", "mysql"], indirect=True)
async def test_legacy_collection_uses_saved_redaction_after_live_secret_rotates(
    run_database, covered
):
    db = run_database
    seed(db)
    initial_secret = "synthetic-token-from-queue-c467"
    delivered_secret = initial_secret if covered else "synthetic-token-at-start-8a62"
    rotated_secret = "synthetic-token-after-delivery-4d88"
    variable = ApiEnvironmentVar(
        env_var_id="secret",
        environment_id="env",
        var_key="token",
        value=initial_secret,
        is_secret=True,
        secret_user_id="u1",
    )
    db.add(variable)
    db.scalar(select(ApiCase)).headers_json = {"Authorization": "Bearer {{token}}"}
    db.commit()

    cases, collections, workers, task, run, item = await _queue_collection(db)
    protect_run(run, [], executor_inputs={"collection_requests": {}})
    redaction_only = run.private_payload
    variable.value = delivered_secret
    db.commit()

    with pytest.raises(AppError) as rejected:
        await workers.snapshot("api", task.task_id)
    assert rejected.value.code == ErrWorkerLeaseLost.code
    assert run.private_payload == redaction_only
    assert (task.status, run.status, item.status) == ("claimed", "queued", "pending")

    await workers.started("api", task.task_id, WorkerTaskEventRequest(workerId="first"))
    snapshot = await workers.snapshot("api", task.task_id)
    payload = snapshot["collectionRun"]["items"][0]["caseRun"]
    assert json.loads(payload["runtimeVarsJson"]) == {"token": delivered_secret}
    assert delivered_secret in payload["request"]["headersJson"]
    assert delivered_secret in private_payload(run)["secrets"]
    stored = run.private_payload
    variable.value = rotated_secret
    db.commit()
    assert await workers.snapshot("api", task.task_id) == snapshot
    assert run.private_payload == stored

    await workers.complete_api_collection_item(
        task.task_id,
        item.item_id,
        WorkerTaskEventRequest(
            workerId="first",
            status="failed",
            request=payload["request"],
            response={"body": delivered_secret},
            runtimeVarsJson={"token": delivered_secret},
            extractResults=[{"success": False, "message": delivered_secret}],
            assertResults=[{"success": False, "message": delivered_secret}],
            errorMessage=delivered_secret,
        ),
    )
    await workers.complete(
        "api",
        task.task_id,
        WorkerTaskEventRequest(workerId="first", status="failed", errorMessage=delivered_secret),
    )

    report = await collections.report("u1", run.collection_run_id)
    child = await cases.get_run("u1", item.case_run_id)
    assert report["errorMessage"] == "********"
    assert report["items"][0]["errorMessage"] == "********"
    assert report["items"][0]["response"]["body"] == "********"
    assert json.loads(report["items"][0]["runtimeVarsJson"]) == {"token": "********"}
    for persisted_result in (report, child):
        assert all(
            secret not in json.dumps(persisted_result)
            for secret in (
                initial_secret,
                delivered_secret,
                rotated_secret,
            )
        )
    assert rotated_secret not in private_payload(run)["secrets"]


@pytest.mark.asyncio
@pytest.mark.parametrize("run_database", ["sqlite", "mysql"], indirect=True)
async def test_collection_snapshot_is_read_only_and_only_replacement_lease_can_finish(run_database):
    db = run_database
    seed(db)
    _, collections, workers, task, run, item = await _queue_collection(db)
    item.files_snapshot = [{"fileId": "obsolete"}]
    task.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()

    with pytest.raises(AppError) as expired:
        await workers.snapshot("api", task.task_id)
    assert expired.value.code == ErrWorkerLeaseLost.code
    with pytest.raises(AppError) as late:
        await workers.started("api", task.task_id, WorkerTaskEventRequest(workerId="first"))
    assert late.value.code == ErrWorkerLeaseLost.code
    assert (task.status, run.status, item.status) == ("claimed", "queued", "pending")
    assert not (task.error_message or run.error_message or item.finished_at)

    # Simulate the requeue committed by a maintenance operation before the
    # replacement worker acquires its lease through the normal claim entry.
    task.status, task.worker_id, task.lease_expires_at = "pending", "", None
    db.commit()
    claim = await workers.claim("api", WorkerClaimRequest(workerId="replacement"))
    assert claim["taskId"] == task.task_id
    with pytest.raises(AppError) as stale:
        await workers.started("api", task.task_id, WorkerTaskEventRequest(workerId="first"))
    assert stale.value.code == ErrForbidden.code
    assert (task.status, run.status, item.status) == ("claimed", "queued", "pending")

    with pytest.raises(AppError) as incompatible:
        await workers.started("api", task.task_id, WorkerTaskEventRequest(workerId="replacement"))
    assert incompatible.value.code == ErrWorkerLeaseLost.code
    report = await collections.report("u1", run.collection_run_id)
    assert report["status"] == "failed" and report["skippedCount"] == 1
    assert "请重新发起运行" in report["errorMessage"]


@pytest.mark.asyncio
@pytest.mark.parametrize("run_database", ["sqlite", "mysql"], indirect=True)
async def test_stop_before_collection_start_takes_precedence_over_incompatible_inputs(run_database):
    db = run_database
    seed(db)
    cases, collections, workers, task, run, item = await _queue_collection(db)
    item.files_snapshot = [{"fileId": "obsolete"}]
    db.commit()
    session = AsyncSessionAdapter(db)
    stopped = await stop_run(
        "api-collection", run.collection_run_id, "u1", session, cases, collections, None
    )
    assert stopped == {"status": "stopping"}

    with pytest.raises(AppError) as rejection:
        await workers.started("api", task.task_id, WorkerTaskEventRequest(workerId="first"))
    assert rejection.value.code == ErrWorkerLeaseLost.code
    assert (task.status, run.status, item.status) == ("canceled", "canceled", "skipped")
    assert run.error_message == item.error_message == "运行已停止"
    assert (run.success_count, run.error_count, run.skipped_count) == (0, 0, 1)


@pytest.mark.asyncio
async def test_collection_snapshot_permission_failure_does_not_close_the_run(db):
    seed(db)
    _, _, workers, task, run, item = await _queue_collection(db)
    db.add(
        ApiEnvironmentVar(
            env_var_id="private",
            environment_id="env",
            var_key="private",
            value="synthetic-other-actor-private-744c",
            is_secret=True,
            secret_user_id="u2",
        )
    )
    db.commit()

    with pytest.raises(AppError) as rejected:
        await workers.snapshot("api", task.task_id)
    assert rejected.value.code == ErrForbidden.code
    assert (task.status, run.status, item.status) == ("claimed", "queued", "pending")
    assert not (task.error_message or run.error_message or item.finished_at)


@pytest.mark.asyncio
@pytest.mark.parametrize("run_database", ["mysql"], indirect=True)
async def test_collection_snapshot_waits_for_concurrent_project_revocation(run_database):
    db = run_database
    seed(db)
    db.add(ProjectMember(project_id="p1", user_id="u2", role="member"))
    db.commit()
    _, _, workers, task, run, _ = await _queue_collection(db, actor="u2")
    task_id, run_id = task.task_id, run.collection_run_id
    snapshot = await workers.snapshot("api", task_id)
    assert snapshot["collectionRun"]["items"][0]["caseRun"]["request"]["url"].endswith("/ping")
    db.rollback()

    engine, sessions = async_sessions(db.get_bind(), isolation_level="REPEATABLE READ")
    try:
        async with sessions() as revoker, sessions() as reader:
            connection_id = await revoker.scalar(text("SELECT CONNECTION_ID()"))
            revoked = await revoke_executions(revoker, actor="u2", project_id="p1")
            assert revoked == [("api", run_id, task_id)]
            member = await revoker.scalar(
                select(ProjectMember).where(
                    ProjectMember.project_id == "p1", ProjectMember.user_id == "u2"
                )
            )
            await revoker.delete(member)
            await revoker.flush()

            async def read_snapshot():
                service = WorkerTaskService(WorkerTaskRepository(reader))
                with pytest.raises(AppError) as rejected:
                    await service.snapshot("api", task_id)
                assert rejected.value.code == ErrWorkerLeaseLost.code

            async with asyncio.TaskGroup() as concurrent:
                concurrent.create_task(read_snapshot())
                await wait_for_lock_wait(revoker, blocked_by=connection_id)
                await revoker.commit()
    finally:
        await engine.dispose()

    assert db.get(WorkerTask, task.id).status == "failed"
    assert db.get(ApiCollectionRun, run.id).skipped_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy", [False, True], ids=["frozen", "legacy"])
@pytest.mark.parametrize("run_database", ["sqlite", "mysql"], indirect=True)
async def test_collection_started_replay_preserves_running_item_during_stop(run_database, legacy):
    db = run_database
    seed(db)
    cases, collections, workers, task, run, item = await _queue_collection(db)
    if legacy:
        run.private_payload = None
        db.commit()
    # Older Workers may omit startedAt. The parent still records the start.
    start = WorkerTaskEventRequest(workerId="first", runId=run.collection_run_id)
    await workers.started("api", task.task_id, start)
    assert task.started_at is None and run.started_at is not None
    await workers.start_api_collection_item(task.task_id, item.item_id, start)
    stopped = await stop_run(
        "api-collection",
        run.collection_run_id,
        "u1",
        AsyncSessionAdapter(db),
        cases,
        collections,
        None,
    )
    assert stopped == {"status": "stopping"}
    lease, started_at = task.lease_expires_at, run.started_at

    replay = await workers.started("api", task.task_id, start)
    assert replay == {"taskId": task.task_id, "workerId": "first"}
    assert (task.status, run.status, item.status) == ("stopping", "stopping", "running")
    assert task.lease_expires_at == lease and run.started_at == started_at
    assert not (task.finished_at or run.finished_at or item.finished_at)
    with pytest.raises(AppError) as denied:
        await workers.snapshot("api", task.task_id)
    assert denied.value.code == ErrWorkerLeaseLost.code
    assert await workers.control_state("api", task.task_id, "first") == {"stopRequested": True}

    completed = await workers.complete(
        "api", task.task_id, start.model_copy(update={"status": "canceled"})
    )
    assert completed["status"] == "canceled"
    assert (task.status, run.status, item.status) == ("canceled", "canceled", "canceled")
    assert (run.success_count, run.failed_count, run.error_count, run.skipped_count) == (0, 0, 0, 0)
    assert task.finished_at and run.finished_at and item.finished_at


async def _expire_collections(db, workers):
    if db.get_bind().dialect.name != "mysql":
        return await WorkerLeaseRecovery(workers.repository).expire_leases("api")
    # Release the fixture reader's repeatable-read view before inspecting
    # the recovery committed by the separate reaper session.
    db.rollback()
    engine, sessions = async_sessions(db.get_bind(), isolation_level="REPEATABLE READ")
    try:
        async with sessions() as reaper:
            count = await WorkerLeaseRecovery(WorkerTaskRepository(reaper)).expire_leases("api")
    finally:
        await engine.dispose()
    db.expire_all()
    return count


@pytest.mark.asyncio
@pytest.mark.parametrize("run_database", ["sqlite", "mysql"], indirect=True)
async def test_stopped_unfrozen_collection_expires_as_canceled(run_database):
    from dataclasses import replace

    from httpx import ASGITransport, AsyncClient

    from testing_agent.api.deps import get_worker_task_service
    from testing_agent.app import create_app
    from testing_agent.core.config import get_settings

    db = run_database
    seed(db)
    db.add(
        row(
            ApiCase,
            case_id="pending-case",
            collection_id="collection",
            method="GET",
            url_template="/pending",
        )
    )
    db.commit()
    cases, collections, workers, task, run, _ = await _queue_collection(db)
    task_id, run_id = task.task_id, run.collection_run_id
    items = {item.case_id: item for item in db.scalars(select(ApiCollectionRunItem))}
    completed, pending = items["api-case"], items["pending-case"]
    # Reproduce an old START that acknowledged the task without sealing inputs.
    run.private_payload = None
    start = WorkerTaskEventRequest(workerId="first", runId=run_id)
    await apply_event_to_task(task, start, "running")
    await api_domain.mark_started(workers.repository, task, None)
    db.commit()
    await workers.start_api_collection_item(task_id, completed.item_id, start)
    await workers.complete_api_collection_item(
        task_id,
        completed.item_id,
        start.model_copy(update={"status": "success", "response": {"body": "existing result"}}),
    )
    db.expire_all()
    before_stop = await collections.report("u1", run_id)
    saved_result = next(entry for entry in before_stop["items"] if entry["caseId"] == "api-case")
    assert saved_result["status"] == "success"
    assert saved_result["response"] == {"body": "existing result"}
    stopped = await stop_run(
        "api-collection", run_id, "u1", AsyncSessionAdapter(db), cases, collections, None
    )
    assert stopped == {"status": "stopping"}

    def assert_waiting_for_recovery():
        assert (task.status, run.status, completed.status, pending.status) == (
            "stopping",
            "stopping",
            "success",
            "pending",
        )
        assert (run.success_count, run.error_count, run.skipped_count) == (1, 0, 0)
        assert run.private_payload is None
        assert not (task.finished_at or run.finished_at or pending.finished_at)

    lease = task.lease_expires_at
    settings = replace(get_settings(), worker_key="isolated-stop-recovery-test-worker-token")
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_worker_task_service] = lambda: workers
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        rejected = await client.get(
            f"/internal/api-worker/tasks/{task_id}/snapshot",
            headers={"X-Worker-Token": settings.worker_key},
        )
    assert rejected.status_code == 409
    assert rejected.json()["code"] == ErrWorkerLeaseLost.code
    assert_waiting_for_recovery()
    assert task.lease_expires_at == lease
    task.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()

    if db.get_bind().dialect.name == "mysql":
        engine, sessions = async_sessions(db.get_bind(), isolation_level="REPEATABLE READ")
        try:
            async with sessions() as holder, sessions() as sweeper:
                await find_task(holder, "api", task_id)
                expiry = WorkerLeaseRecovery(WorkerTaskRepository(sweeper)).expire_leases("api")
                assert await asyncio.wait_for(expiry, timeout=5) == 0
                assert_waiting_for_recovery()
        finally:
            await engine.dispose()

    assert await _expire_collections(db, workers) == 1
    report = await collections.report("u1", run_id)
    assert (task.status, report["status"], report["errorMessage"]) == (
        "canceled",
        "canceled",
        "运行已停止",
    )
    assert task.error_message == report["errorMessage"]
    assert (
        report["successCount"],
        report["failedCount"],
        report["errorCount"],
        report["skippedCount"],
    ) == (1, 0, 0, 1)
    entries = {entry["caseId"]: entry for entry in report["items"]}
    assert entries["api-case"] == saved_result
    assert entries["pending-case"]["status"] == "skipped"
    assert entries["pending-case"]["errorMessage"] == report["errorMessage"]
    assert entries["pending-case"]["finishedAt"] and report["finishedAt"]
    finished = task.finished_at
    assert finished and task.lease_expires_at == finished
    assert run.private_payload is None

    assert await _expire_collections(db, workers) == 0
    assert await collections.report("u1", run_id) == report
    assert task.finished_at == task.lease_expires_at == finished


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy", [False, True], ids=["frozen", "legacy"])
@pytest.mark.parametrize("restore", [False, True], ids=["rotate", "restore"])
@pytest.mark.parametrize("run_database", ["sqlite", "mysql"], indirect=True)
async def test_collection_expiry_uses_upgrade_boundary_despite_environment_changes(
    run_database, legacy, restore
):
    db = run_database
    seed(db)
    for case_id in ("finished-case", "pending-case"):
        db.add(
            row(
                ApiCase,
                case_id=case_id,
                collection_id="collection",
                method="GET",
                url_template="/ping",
            )
        )
    queued = "synthetic-token-before-upgrade-068f"
    rotated = "synthetic-token-after-upgrade-e3ab"
    variable = ApiEnvironmentVar(
        env_var_id="secret",
        environment_id="env",
        var_key="token",
        value=queued,
        is_secret=True,
        secret_user_id="u1",
    )
    db.add(variable)
    db.commit()
    _, collections, workers, task, run, _ = await _queue_collection(db)
    items = {item.case_id: item for item in db.scalars(select(ApiCollectionRunItem))}
    start = WorkerTaskEventRequest(workerId="first", runId=run.collection_run_id)
    if not legacy:
        await workers.started("api", task.task_id, start)
    else:
        # The previous version acknowledged started without saving request
        # inputs. Model that persisted state with the same event writers.
        protect_run(run, [], executor_inputs={"collection_requests": {}})
        await apply_event_to_task(task, start, "running")
        await api_domain.mark_started(workers.repository, task, None)
        db.commit()
    await workers.start_api_collection_item(task.task_id, items["finished-case"].item_id, start)
    await workers.complete_api_collection_item(
        task.task_id,
        items["finished-case"].item_id,
        start.model_copy(update={"status": "success"}),
    )
    await workers.start_api_collection_item(task.task_id, items["api-case"].item_id, start)
    if restore:
        variable.value = rotated
    db.commit()

    saved = run.private_payload
    if legacy:
        with pytest.raises(AppError, match="升级交接") as rejected:
            await workers.snapshot("api", task.task_id)
        assert rejected.value.http_code == 409
    else:
        snapshot = await workers.snapshot("api", task.task_id)
        assert len(snapshot["collectionRun"]["items"]) == 3
        selected = snapshot["collectionRun"]["items"][0]["caseRun"]
        assert json.loads(selected["runtimeVarsJson"]) == {"token": queued}
    assert run.private_payload == saved
    assert (task.status, run.status, items["api-case"].status) == ("running", "running", "running")
    assert not (task.error_message or run.error_message or items["api-case"].finished_at)
    # Exercise both orders: a formerly covered value stops being covered, or
    # the environment is restored after the GET. The durable facts stay fixed.
    variable.value = queued if restore else rotated
    task.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    assert await _expire_collections(db, workers) == 1
    assert run.private_payload == saved
    report = await collections.report("u1", run.collection_run_id)
    entries = {entry["caseId"]: entry for entry in report["items"]}
    assert (report["successCount"], report["errorCount"], report["skippedCount"]) == (1, 1, 1)
    assert {key: entry["status"] for key, entry in entries.items()} == {
        "finished-case": "success",
        "api-case": "error",
        "pending-case": "skipped",
    }
    assert task.finished_at and report["finishedAt"]
    for key in ("api-case", "pending-case"):
        assert entries[key]["finishedAt"]
    if legacy:
        assert task.status == report["status"] == "failed"
        assert "升级交接时缺少已冻结的请求快照，请重新发起运行" in report["errorMessage"]
        assert task.error_message == report["errorMessage"]
        assert (
            entries["api-case"]["errorMessage"]
            == entries["pending-case"]["errorMessage"]
            == task.error_message
        )
    else:
        assert task.status == report["status"] == "error"
        assert report["errorMessage"] == "Worker 心跳超时，执行已终止，请重试"
        assert entries["api-case"]["errorMessage"] == "Worker 失联"


@pytest.mark.asyncio
@pytest.mark.parametrize("run_database", ["sqlite", "mysql"], indirect=True)
async def test_invalid_legacy_template_does_not_block_other_expired_collections(run_database):
    db = run_database
    seed(db)
    _, collections, workers, old_task, old_run, _ = await _queue_collection(db)
    old_run.private_payload = None
    start = WorkerTaskEventRequest(workerId="first")
    await apply_event_to_task(old_task, start, "running")
    await api_domain.mark_started(workers.repository, old_task, None)
    db.commit()

    async def queue(worker_id):
        output = await collections.run(
            "u1", "collection", RunApiCollectionRequest(environmentId="env")
        )
        claim = await workers.claim("api", WorkerClaimRequest(workerId=worker_id))
        run = db.scalar(
            select(ApiCollectionRun).where(
                ApiCollectionRun.collection_run_id == output["collectionRunId"]
            )
        )
        task = db.scalar(select(WorkerTask).where(WorkerTask.task_id == claim["taskId"]))
        return run, task

    valid_run, valid_task = await queue("valid")
    await workers.started("api", valid_task.task_id, WorkerTaskEventRequest(workerId="valid"))
    unreadable_run, unreadable_task = await queue("unreadable")
    await workers.started(
        "api", unreadable_task.task_id, WorkerTaskEventRequest(workerId="unreadable")
    )
    unreadable_run.private_payload = "unreadable-encrypted-snapshot"
    unfrozen_run, unfrozen_task = await queue("unfrozen")
    unfrozen_run.private_payload = None
    db.scalar(select(ApiCase)).url_template = "/{{$randomInt synthetic-invalid-argument}}"
    timeout = datetime.now(UTC) - timedelta(seconds=1)
    old_task.lease_expires_at = valid_task.lease_expires_at = timeout
    unreadable_task.lease_expires_at = timeout
    db.commit()

    with pytest.raises(AppError) as rejected:
        await workers.started(
            "api", unfrozen_task.task_id, WorkerTaskEventRequest(workerId="unfrozen")
        )
    assert rejected.value.http_code == 409
    start_report = await collections.report("u1", unfrozen_run.collection_run_id)
    assert (start_report["status"], start_report["skippedCount"]) == ("failed", 1)
    assert "请重新发起运行" in start_report["errorMessage"]
    assert "synthetic-invalid-argument" not in start_report["errorMessage"]

    assert await _expire_collections(db, workers) == 3
    old_report = await collections.report("u1", old_run.collection_run_id)
    valid_report = await collections.report("u1", valid_run.collection_run_id)
    assert (old_task.status, old_report["status"], old_report["skippedCount"]) == (
        "failed",
        "failed",
        1,
    )
    assert "升级交接" in old_report["errorMessage"]
    assert old_report["items"][0]["errorMessage"] == old_report["errorMessage"]
    assert (valid_task.status, valid_report["status"], valid_report["skippedCount"]) == (
        "error",
        "error",
        1,
    )
    assert "Worker 心跳超时" in valid_report["errorMessage"]
    unreadable_report = await collections.report("u1", unreadable_run.collection_run_id)
    assert (
        unreadable_task.status,
        unreadable_report["status"],
        unreadable_report["skippedCount"],
    ) == (
        "failed",
        "failed",
        1,
    )
    assert "请重新发起运行" in unreadable_report["errorMessage"]
    assert unreadable_run.private_payload == "unreadable-encrypted-snapshot"


@pytest.mark.asyncio
async def test_collection_expiry_between_items_cannot_report_success(db):
    seed(db)
    db.add(
        row(
            ApiCase, case_id="other", collection_id="collection", method="GET", url_template="/ping"
        )
    )
    db.commit()
    _, _, workers, task, run, item = await _queue_collection(db)
    event = WorkerTaskEventRequest(workerId="first", runId=run.collection_run_id)
    await workers.started("api", task.task_id, event)
    await workers.start_api_collection_item(task.task_id, item.item_id, event)
    await workers.complete_api_collection_item(
        task.task_id, item.item_id, event.model_copy(update={"status": "success"})
    )
    task.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    assert await _expire_collections(db, workers) == 1
    assert (run.success_count, run.skipped_count) == (1, 1)
    assert run.status == task.status == "error"


@pytest.mark.asyncio
@pytest.mark.parametrize("run_database", ["sqlite", "mysql"], indirect=True)
async def test_project_revocation_locks_only_matching_tasks_in_pk_order(run_database):
    db = run_database
    seed(db)
    cases, _ = services(db)
    tasks = []
    for project_id in ("p1", "p2", "p1"):
        result = await cases.run("u1", "api-case", RunApiCaseRequest(environmentId="env"))
        run_id = result["runId"]
        run = db.scalar(select(ApiCaseRun).where(ApiCaseRun.run_id == run_id))
        task = db.scalar(select(WorkerTask).where(WorkerTask.run_id == run_id))
        run.project_id = project_id
        task.project_id = None  # Legacy rows must still follow the frozen run ownership.
        tasks.append(task)
        db.commit()

    expected = [("api", task.run_id, task.task_id) for task in (tasks[0], tasks[2])]
    if db.get_bind().dialect.name == "mysql":
        engine, sessions = async_sessions(db.get_bind(), isolation_level="REPEATABLE READ")
        try:
            async with sessions() as revoker, sessions() as other:
                assert await revoke_executions(revoker, project_id="p1") == expected
                unlocked = await other.scalars(
                    select(WorkerTask.id).order_by(WorkerTask.id).with_for_update(skip_locked=True)
                )
                assert list(unlocked) == [tasks[1].id]
                await revoker.commit()
        finally:
            await engine.dispose()
    else:
        assert await revoke_executions(AsyncSessionAdapter(db), project_id="p1") == expected
        db.commit()
    db.expire_all()
    assert [task.status for task in tasks] == ["failed", "pending", "failed"]


@pytest.mark.asyncio
@pytest.mark.parametrize("run_database", ["mysql"], indirect=True)
async def test_revocation_rechecks_status_and_owner_after_repeatable_read_snapshot(run_database):
    db = run_database
    seed(db)
    cases, _ = services(db)
    run_ids = [
        (await cases.run("u1", "api-case", RunApiCaseRequest(environmentId="env")))["runId"]
        for _ in range(3)
    ]
    engine, sessions = async_sessions(db.get_bind(), isolation_level="REPEATABLE READ")
    try:
        async with sessions() as revoker:
            tasks = list(await revoker.scalars(select(WorkerTask).order_by(WorkerTask.id)))
            runs = list(await revoker.scalars(select(ApiCaseRun).order_by(ApiCaseRun.id)))
            assert [run.run_id for run in runs] == run_ids
            db.scalar(
                select(WorkerTask).where(WorkerTask.run_id == run_ids[0])
            ).status = "completed"
            db.scalar(select(ApiCaseRun).where(ApiCaseRun.run_id == run_ids[1])).project_id = "p2"
            db.commit()
            assert await revoke_executions(revoker, actor="u1", project_id="p1") == [
                ("api", run_ids[2], tasks[2].task_id)
            ]
            await revoker.commit()
        db.expire_all()
        assert list(db.scalars(select(WorkerTask.status).order_by(WorkerTask.id))) == [
            "completed",
            "pending",
            "failed",
        ]
    finally:
        await engine.dispose()
