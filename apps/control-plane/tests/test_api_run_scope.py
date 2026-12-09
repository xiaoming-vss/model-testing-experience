"""API ownership normalization, Worker child execution, and historical rollback."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, select
from support.ai_execution import AsyncSessionAdapter  # noqa: F401
from support.ai_execution import db as db
from support.api_run_scope import run_database as run_database
from support.api_run_scope import (
    seed as seed,
)
from support.api_run_scope import (
    services as services,
)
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
    legacy = (await workers.snapshot("api", claimed["taskId"]))["collectionRun"]["items"][0]
    assert legacy["caseRun"]["request"]["url"] == "https://reconfigured.test/changed"
    assert legacy["caseRun"]["assertRules"][0]["expectedValue"] == "404"
    assert run.private_payload is None


async def _queue_collection(db):
    cases, collections = services(db)
    await collections.run("u1", "collection", RunApiCollectionRequest(environmentId="env"))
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

    if covered:
        snapshot = await workers.snapshot("api", task.task_id)
        prior = snapshot["collectionRun"]["items"][0]["caseRun"]
        assert json.loads(prior["runtimeVarsJson"]) == {"token": initial_secret}
    else:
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
