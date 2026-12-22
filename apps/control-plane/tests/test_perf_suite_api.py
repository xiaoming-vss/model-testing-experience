import asyncio
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select, text
from support.mysql_initialization import mysql as mysql
from support.mysql_initialization import wait_for_lock_wait
from support.perf_api import (
    PERF_YAML,
    environment,
    mixed_case_yaml,
    monitoring_connection,
    worker_headers,
    worker_settings,
)
from support.project_api import account, project
from support.project_api import api as api  # noqa: F401
from support.project_api import concurrency_api as concurrency_api

from testing_agent.api.deps_perf import get_perf_worker_service
from testing_agent.core.config import get_settings
from testing_agent.models.perf_run import PerfRun
from testing_agent.models.perf_suite_run import PerfSuiteRun, PerfSuiteRunItem
from testing_agent.models.worker_task import WorkerTask
from testing_agent.schemas.perf_worker import PerfResultEvent
from testing_agent.services.perf_suite_run import PerfSuiteRunService, suite_run_service
from testing_agent.services.worker import find_task


def _suite(api, headers, project_id, name="suite"):
    response = api.post(
        f"/v1/projects/{project_id}/perf-suites",
        headers=headers,
        json={"name": name, "description": "serial suite"},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _case(api, headers, project_id, suite_id, name="case-a"):
    response = api.post(
        f"/v1/projects/{project_id}/perf-cases",
        headers=headers,
        json={"name": name, "yaml": PERF_YAML, "suiteId": suite_id},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _run_suite(api, headers, suite_id, environment_id, connection_id):
    suite = api.get(f"/v1/perf-suites/{suite_id}", headers=headers).json()["data"]
    sprint = api.post(
        f"/v1/projects/{suite['projectId']}/sprints",
        headers=headers,
        json={
            "name": "perf-sprint",
            "startTime": "2026-10-01T00:00:00Z",
            "endTime": "2026-11-01T00:00:00Z",
        },
    )
    assert sprint.status_code == 200, sprint.text
    sprint_id = sprint.json()["data"]["sprintId"]
    response = api.post(
        f"/v1/perf-suites/{suite_id}/runs",
        headers=headers,
        json={
            "environmentId": environment_id,
            "monitoringConnectionId": connection_id,
            "sprintId": sprint_id,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["sprintId"] == sprint_id
    return response.json()["data"]


def _claim(api, worker_id="worker-suite"):
    response = api.post(
        "/internal/perf-worker/tasks/claim",
        headers=worker_headers(),
        json={"workerId": worker_id},
    )
    if response.status_code == 204:
        return None
    assert response.status_code == 200, response.text
    return response.json()


def _start(api, task_id, worker_id="worker-suite"):
    response = api.post(
        f"/internal/perf-worker/tasks/{task_id}/started",
        headers=worker_headers(),
        json={"workerId": worker_id, "startedAt": "2026-11-17T10:00:00Z"},
    )
    assert response.status_code == 204, response.text


def _complete(api, task_id, run_id, *, status="completed", worker_id="worker-suite"):
    response = api.post(
        f"/internal/perf-worker/tasks/{task_id}/completed",
        headers=worker_headers(),
        json={
            "workerId": worker_id,
            "runId": run_id,
            "status": status,
            "outcome": "inconclusive" if status == "completed" else "execution_error",
            "exitCode": 0,
            "startedAt": "2026-11-17T10:00:00Z",
            "finishedAt": "2026-11-17T10:00:01Z",
            "durationMs": 1000,
            "summary": {},
            "flags": [],
            "errorMessage": "",
            "logTail": "",
            "runner": {"hostname": "runner"},
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _pending_tasks(api, run_ids):
    async def count():
        async with api.app.state.test_sessions() as session:
            return await session.scalar(
                select(func.count())
                .select_from(WorkerTask)
                .where(
                    WorkerTask.domain == "perf",
                    WorkerTask.run_id.in_(run_ids),
                    WorkerTask.status == "pending",
                )
            )

    return asyncio.run(count())


def _setup(api, prefix):
    worker_settings(api)
    _, headers = account(api, prefix)
    project_id = project(api, headers, f"{prefix}-project")
    environment_id = environment(api, headers, project_id)
    connection_id = monitoring_connection(api, headers, project_id)
    suite = _suite(api, headers, project_id, f"{prefix}-suite")
    first = _case(api, headers, project_id, suite["suiteId"], "case-a")
    second = _case(api, headers, project_id, suite["suiteId"], "case-b")
    return headers, suite, first, second, environment_id, connection_id


def test_perf_suite_crud(api):
    worker_settings(api)
    _, headers = account(api, "suite-owner")
    project_id = project(api, headers, "suite-project")
    suite = _suite(api, headers, project_id)
    _case(api, headers, project_id, suite["suiteId"], "first")
    _case(api, headers, project_id, suite["suiteId"], "second")

    detail = api.get(f"/v1/perf-suites/{suite['suiteId']}", headers=headers)
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    assert [item["name"] for item in data["cases"]] == ["first", "second"]
    assert [item["orderNo"] for item in data["cases"]] == [1, 2]
    assert data["caseCount"] == 2

    listed = api.get(f"/v1/projects/{project_id}/perf-suites", headers=headers)
    assert listed.status_code == 200, listed.text
    assert listed.json()["data"]["total"] == 1
    assert listed.json()["data"]["items"][0]["caseCount"] == 2


def test_perf_suite_list_reports_latest_run(api):
    headers, suite, _, _, environment_id, connection_id = _setup(api, "suite-latest-run")
    run = _run_suite(api, headers, suite["suiteId"], environment_id, connection_id)

    listed = api.get(f"/v1/projects/{suite['projectId']}/perf-suites", headers=headers)

    assert listed.status_code == 200, listed.text
    item = listed.json()["data"]["items"][0]
    assert item["lastRunStatus"] == run["status"]
    assert item["caseCount"] == 2


def test_suite_detail_reports_invalidated_cases(api):
    worker_settings(api)
    _, headers = account(api, "suite-invalidated")
    project_id = project(api, headers, "suite-invalidated-project")
    suite = _suite(api, headers, project_id)
    first = _case(api, headers, project_id, suite["suiteId"], "first")
    _case(api, headers, project_id, suite["suiteId"], "second")

    invalidated = api.post(
        f"/v1/projects/{project_id}/perf-cases/batch-invalidation",
        headers=headers,
        json={"caseIds": [first["caseId"]], "invalidated": True},
    )
    assert invalidated.status_code == 200, invalidated.text

    cases = api.get(f"/v1/perf-suites/{suite['suiteId']}", headers=headers).json()["data"]["cases"]
    assert cases[0]["invalidatedAt"] is not None
    assert cases[1]["invalidatedAt"] is None

    restored = api.post(
        f"/v1/projects/{project_id}/perf-cases/batch-invalidation",
        headers=headers,
        json={"caseIds": [first["caseId"]], "invalidated": False},
    )
    assert restored.status_code == 200, restored.text

    cases = api.get(f"/v1/perf-suites/{suite['suiteId']}", headers=headers).json()["data"]["cases"]
    assert [case["invalidatedAt"] for case in cases] == [None, None]


def test_suite_run_requires_sprint_from_same_project(api):
    headers, suite, _, _, environment_id, connection_id = _setup(api, "suite-sprint")
    path = f"/v1/perf-suites/{suite['suiteId']}/runs"
    body = {"environmentId": environment_id, "monitoringConnectionId": connection_id}
    assert api.post(path, headers=headers, json=body).status_code == 400
    other = project(api, headers, "other-project")
    sprint = api.post(
        f"/v1/projects/{other}/sprints",
        headers=headers,
        json={
            "name": "other",
            "startTime": "2026-10-01T00:00:00Z",
            "endTime": "2026-11-01T00:00:00Z",
        },
    )
    assert sprint.status_code == 200
    body["sprintId"] = sprint.json()["data"]["sprintId"]
    assert api.post(path, headers=headers, json=body).status_code == 400


def test_perf_suite_runs_cases_serially(api):
    headers, suite, _first, _second, environment_id, connection_id = _setup(api, "suite-serial")

    run = _run_suite(api, headers, suite["suiteId"], environment_id, connection_id)
    suite_run_id = run["suiteRunId"]
    assert run["status"] == "running"
    assert run["totalCount"] == 2
    assert [item["status"] for item in run["items"]] == ["queued", "pending"]
    child_ids = [item["childRunId"] for item in run["items"]]
    assert _pending_tasks(api, child_ids) == 1

    first_task = _claim(api)
    assert first_task["runId"] == child_ids[0]
    snapshot = api.get(
        f"/internal/perf-worker/tasks/{first_task['taskId']}/snapshot",
        headers=worker_headers(),
        params={"workerId": "worker-suite"},
    )
    assert snapshot.status_code == 200, snapshot.text
    spec = snapshot.json()["runSpec"]
    assert spec["projectId"] == suite["projectId"]
    assert spec["sprintId"] == run["sprintId"]
    child = api.get(f"/v1/perf-runs/{child_ids[0]}", headers=headers).json()["data"]
    assert child["sprintId"] == run["sprintId"]
    assert child["sprintName"] == "perf-sprint"
    assert spec["suiteId"] == suite["suiteId"]
    assert spec["suiteRunId"] == suite_run_id
    assert spec["caseId"] == _first["caseId"]
    _start(api, first_task["taskId"])
    _complete(api, first_task["taskId"], child_ids[0])

    detail = api.get(f"/v1/perf-suite-runs/{suite_run_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    assert data["status"] == "running"
    assert data["completedCount"] == 1
    assert [item["status"] for item in data["items"]] == ["completed", "queued"]
    assert _pending_tasks(api, child_ids) == 1

    second_task = _claim(api)
    assert second_task["runId"] == child_ids[1]
    assert _claim(api) is None
    _start(api, second_task["taskId"])
    _complete(api, second_task["taskId"], child_ids[1])

    detail = api.get(f"/v1/perf-suite-runs/{suite_run_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    assert data["status"] == "completed"
    assert data["outcome"] == "inconclusive"
    assert data["completedCount"] == 2
    assert data["failedCount"] == 0
    assert [item["status"] for item in data["items"]] == ["completed", "completed"]

    listed = api.get(
        f"/v1/projects/{suite['projectId']}/perf-suite-runs",
        headers=headers,
        params={"suiteId": suite["suiteId"]},
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["data"]["total"] == 1


def test_perf_suite_repeated_dispatch_and_completion_preserve_serial_order(api):
    headers, suite, _, _, environment_id, connection_id = _setup(api, "suite-repeat")
    _case(api, headers, suite["projectId"], suite["suiteId"], "case-c")
    run = _run_suite(api, headers, suite["suiteId"], environment_id, connection_id)
    suite_run_id = run["suiteRunId"]
    child_ids = [item["childRunId"] for item in run["items"]]

    async def retry_dispatch():
        async with api.app.state.test_sessions() as session:
            await suite_run_service(session).start_next(suite_run_id)

    asyncio.run(retry_dispatch())
    assert _pending_tasks(api, child_ids) == 1
    first = _claim(api)
    _start(api, first["taskId"])
    _complete(api, first["taskId"], child_ids[0])
    _complete(api, first["taskId"], child_ids[0])
    detail = _suite_detail(api, headers, suite_run_id)
    assert [item["status"] for item in detail["items"]] == ["completed", "queued", "pending"]
    assert _pending_tasks(api, child_ids) == 1


@pytest.mark.parametrize("concurrency_api", ["mysql"], indirect=True)
def test_mysql_worker_replay_and_recovery_dispatch_at_most_one_child(concurrency_api, monkeypatch):
    from testing_agent.services import perf_worker

    api = concurrency_api
    # Leave the committed child result for the competing callback and lease scan.
    monkeypatch.setattr(perf_worker, "on_child_completed_after_commit", AsyncMock())
    headers, suite, _, _, environment_id, connection_id = _setup(api, "suite-race")
    _case(api, headers, suite["projectId"], suite["suiteId"], "case-c")
    run = _run_suite(api, headers, suite["suiteId"], environment_id, connection_id)
    suite_run_id = run["suiteRunId"]
    child_ids = [item["childRunId"] for item in run["items"]]
    first = _claim(api)
    _start(api, first["taskId"])
    _complete(api, first["taskId"], child_ids[0])

    async def race():
        ready = asyncio.Barrier(3)

        async def attempt(method, *args):
            async with api.app.state.test_sessions() as session:
                service = suite_run_service(session)
                items = await service.repository.list_items(suite_run_id)
                assert [item.status for item in items] == ["running", "pending", "pending"]
                # All three sessions enter with the same REPEATABLE READ snapshot.
                await ready.wait()
                await method(service, *args)

        await asyncio.wait_for(
            asyncio.gather(
                attempt(PerfSuiteRunService.start_next, suite_run_id),
                attempt(PerfSuiteRunService.on_child_completed, child_ids[0]),
                attempt(PerfSuiteRunService.reconcile_active),
            ),
            timeout=10,
        )

    asyncio.run(race())
    detail = _suite_detail(api, headers, suite_run_id)
    assert [item["status"] for item in detail["items"]] == ["completed", "queued", "pending"]
    assert detail["completedCount"] == 1
    assert _pending_tasks(api, child_ids) == 1


@pytest.mark.parametrize("concurrency_api", ["mysql"], indirect=True)
def test_mysql_suite_stop_preserves_completion_holding_task_lock(concurrency_api):
    api = concurrency_api
    headers, suite, _, _, environment_id, connection_id = _setup(api, "suite-stop-race")
    settings = api.app.dependency_overrides[get_settings]()
    run = _run_suite(api, headers, suite["suiteId"], environment_id, connection_id)
    suite_run_id = run["suiteRunId"]
    child_ids = [item["childRunId"] for item in run["items"]]
    first = _claim(api)
    _start(api, first["taskId"])

    async def race():
        sessions = api.app.state.test_sessions
        async with sessions() as worker, sessions() as stopper, sessions() as observer:
            blocker_id = await worker.scalar(text("SELECT CONNECTION_ID()"))
            await find_task(worker, "perf", first["taskId"])
            async with asyncio.timeout(10), asyncio.TaskGroup() as group:
                stop = group.create_task(
                    suite_run_service(stopper).stop(run["triggerUserId"], suite_run_id)
                )
                await wait_for_lock_wait(observer, blocked_by=blocker_id)
                result = await get_perf_worker_service(worker, settings).complete(
                    first["taskId"],
                    PerfResultEvent(
                        worker_id="worker-suite",
                        run_id=child_ids[0],
                        status="completed",
                        outcome="inconclusive",
                    ),
                )
                assert result["status"] == "success"
            assert stop.result()["status"] == "canceled"

    asyncio.run(race())
    detail = _suite_detail(api, headers, suite_run_id)
    assert [item["status"] for item in detail["items"]] == ["completed", "skipped"]
    assert [_run_status(api, headers, child) for child in child_ids] == ["completed", "canceled"]
    assert _pending_tasks(api, child_ids) == 0


def test_perf_suite_continues_after_case_failure(api):
    headers, suite, _first, _second, environment_id, connection_id = _setup(api, "suite-fail")
    run = _run_suite(api, headers, suite["suiteId"], environment_id, connection_id)
    child_ids = [item["childRunId"] for item in run["items"]]

    first_task = _claim(api)
    _start(api, first_task["taskId"])
    _complete(api, first_task["taskId"], child_ids[0], status="failed")

    detail = api.get(f"/v1/perf-suite-runs/{run['suiteRunId']}", headers=headers).json()["data"]
    assert detail["status"] == "running"
    assert detail["failedCount"] == 1
    assert [item["status"] for item in detail["items"]] == ["failed", "queued"]

    second_task = _claim(api)
    _start(api, second_task["taskId"])
    _complete(api, second_task["taskId"], child_ids[1])

    detail = api.get(f"/v1/perf-suite-runs/{run['suiteRunId']}", headers=headers).json()["data"]
    assert detail["status"] == "completed"
    assert detail["outcome"] == "inconclusive"
    assert detail["failedCount"] == 1
    assert detail["completedCount"] == 1


def test_perf_suite_detail_while_stopping_claimed_task(api):
    headers, suite, _, _, environment_id, connection_id = _setup(api, "suite-stop-claimed")
    run = _run_suite(api, headers, suite["suiteId"], environment_id, connection_id)
    task = _claim(api)
    assert task["runId"] == run["items"][0]["childRunId"]
    stopped = api.post(f"/v1/perf-suite-runs/{run['suiteRunId']}/stop", headers=headers)
    assert stopped.json()["data"]["status"] == "stopping"
    detail = _suite_detail(api, headers, run["suiteRunId"])
    assert detail["status"] == "stopping"
    assert detail["items"][0]["status"] == "queued"


def test_perf_suite_stop_skips_remaining_cases(api):
    headers, suite, _first, _second, environment_id, connection_id = _setup(api, "suite-stop")
    run = _run_suite(api, headers, suite["suiteId"], environment_id, connection_id)
    child_ids = [item["childRunId"] for item in run["items"]]

    first_task = _claim(api)
    _start(api, first_task["taskId"])
    stopped = api.post(f"/v1/perf-suite-runs/{run['suiteRunId']}/stop", headers=headers)
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["data"]["status"] == "stopping"

    heartbeat = api.post(
        f"/internal/perf-worker/tasks/{first_task['taskId']}/heartbeat",
        headers=worker_headers(),
        json={"workerId": "worker-suite"},
    )
    assert heartbeat.status_code == 200, heartbeat.text
    assert heartbeat.json()["stopRequested"] is True

    _complete(api, first_task["taskId"], child_ids[0])

    detail = api.get(f"/v1/perf-suite-runs/{run['suiteRunId']}", headers=headers).json()["data"]
    assert detail["status"] == "canceled"
    assert detail["outcome"] == "stopped"
    assert detail["completedCount"] == 0
    assert detail["skippedCount"] == 1
    assert [item["status"] for item in detail["items"]] == ["canceled", "skipped"]
    assert _pending_tasks(api, child_ids) == 0


def _run_status(api, headers, run_id):
    response = api.get(f"/v1/perf-runs/{run_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]["status"]


def _suite_detail(api, headers, suite_run_id):
    response = api.get(f"/v1/perf-suite-runs/{suite_run_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_stopping_child_run_cascades_to_suite(api):
    headers, suite, _first, _second, environment_id, connection_id = _setup(api, "suite-child-stop")
    run = _run_suite(api, headers, suite["suiteId"], environment_id, connection_id)
    child_ids = [item["childRunId"] for item in run["items"]]

    stopped = api.post(f"/v1/perf-runs/{child_ids[0]}/stop", headers=headers)
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["data"]["status"] == "canceled"

    detail = _suite_detail(api, headers, run["suiteRunId"])
    assert detail["status"] == "canceled"
    assert detail["outcome"] == "stopped"
    assert [item["status"] for item in detail["items"]] == ["canceled", "skipped"]
    assert _pending_tasks(api, child_ids) == 0
    assert [_run_status(api, headers, child_id) for child_id in child_ids] == ["canceled"] * 2


def test_stopping_an_unstarted_child_run_stops_the_running_one(api):
    headers, suite, _first, _second, environment_id, connection_id = _setup(
        api, "suite-child-stop-running"
    )
    run = _run_suite(api, headers, suite["suiteId"], environment_id, connection_id)
    child_ids = [item["childRunId"] for item in run["items"]]

    first_task = _claim(api)
    _start(api, first_task["taskId"])
    stopped = api.post(f"/v1/perf-runs/{child_ids[1]}/stop", headers=headers)
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["data"]["status"] == "canceled"

    detail = _suite_detail(api, headers, run["suiteRunId"])
    assert detail["status"] == "stopping"
    assert [item["status"] for item in detail["items"]] == ["running", "skipped"]
    assert _run_status(api, headers, child_ids[0]) == "stopping"
    assert _run_status(api, headers, child_ids[1]) == "canceled"

    heartbeat = api.post(
        f"/internal/perf-worker/tasks/{first_task['taskId']}/heartbeat",
        headers=worker_headers(),
        json={"workerId": "worker-suite"},
    )
    assert heartbeat.status_code == 200, heartbeat.text
    assert heartbeat.json()["stopRequested"] is True

    _complete(api, first_task["taskId"], child_ids[0])

    detail = _suite_detail(api, headers, run["suiteRunId"])
    assert detail["status"] == "canceled"
    assert detail["outcome"] == "stopped"
    assert [item["status"] for item in detail["items"]] == ["canceled", "skipped"]
    assert _pending_tasks(api, child_ids) == 0


def test_stopping_an_unstarted_child_run_cancels_the_queued_one(api):
    headers, suite, _first, _second, environment_id, connection_id = _setup(
        api, "suite-child-stop-queued"
    )
    run = _run_suite(api, headers, suite["suiteId"], environment_id, connection_id)
    child_ids = [item["childRunId"] for item in run["items"]]

    stopped = api.post(f"/v1/perf-runs/{child_ids[1]}/stop", headers=headers)
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["data"]["status"] == "canceled"

    detail = _suite_detail(api, headers, run["suiteRunId"])
    assert detail["status"] == "canceled"
    assert detail["outcome"] == "stopped"
    assert [item["status"] for item in detail["items"]] == ["canceled", "skipped"]
    assert _pending_tasks(api, child_ids) == 0
    assert _claim(api) is None
    assert [_run_status(api, headers, child_id) for child_id in child_ids] == ["canceled"] * 2


def test_suite_stop_leaves_no_open_child_run(api):
    headers, suite, _first, _second, environment_id, connection_id = _setup(api, "suite-stop-open")
    run = _run_suite(api, headers, suite["suiteId"], environment_id, connection_id)
    child_ids = [item["childRunId"] for item in run["items"]]

    stopped = api.post(f"/v1/perf-suite-runs/{run['suiteRunId']}/stop", headers=headers)
    assert stopped.status_code == 200, stopped.text

    detail = _suite_detail(api, headers, run["suiteRunId"])
    assert detail["status"] == "canceled"
    assert [_run_status(api, headers, child_id) for child_id in child_ids] == ["canceled"] * 2


def test_deleting_suite_cascades_cases_and_run_history(api):
    headers, suite, _first, _second, environment_id, connection_id = _setup(api, "suite-delete")
    run = _run_suite(api, headers, suite["suiteId"], environment_id, connection_id)
    child_ids = [item["childRunId"] for item in run["items"]]
    first_task = _claim(api)
    _start(api, first_task["taskId"])
    _complete(api, first_task["taskId"], child_ids[0])

    deleted = api.delete(f"/v1/perf-suites/{suite['suiteId']}", headers=headers)
    assert deleted.status_code == 200, deleted.text
    assert api.get(f"/v1/perf-suites/{suite['suiteId']}", headers=headers).status_code == 404
    assert api.get(f"/v1/perf-suite-runs/{run['suiteRunId']}", headers=headers).status_code == 404
    assert api.get(f"/v1/perf-runs/{child_ids[0]}", headers=headers).status_code == 404
    assert _pending_tasks(api, child_ids) == 0


def test_perf_run_list_filters_trigger_type(api):
    headers, suite, first, _second, environment_id, connection_id = _setup(api, "run-list")
    suite_run = _run_suite(api, headers, suite["suiteId"], environment_id, connection_id)
    child_ids = [item["childRunId"] for item in suite_run["items"]]
    project_id = suite["projectId"]

    manual_empty = api.get(
        f"/v1/projects/{project_id}/perf-runs",
        headers=headers,
        params={"triggerType": "manual"},
    )
    assert manual_empty.status_code == 200, manual_empty.text
    assert manual_empty.json()["data"] == {"total": 0, "items": []}

    created = api.post(
        f"/v1/perf-cases/{first['caseId']}/runs",
        headers=headers,
        json={"environmentId": environment_id, "monitoringConnectionId": connection_id},
    )
    assert created.status_code == 200, created.text
    manual_run_id = created.json()["data"]["runId"]

    manual = api.get(
        f"/v1/projects/{project_id}/perf-runs",
        headers=headers,
        params={"triggerType": "manual"},
    )
    assert manual.status_code == 200, manual.text
    assert manual.json()["data"]["total"] == 1
    assert [item["runId"] for item in manual.json()["data"]["items"]] == [manual_run_id]

    suite_only = api.get(
        f"/v1/projects/{project_id}/perf-runs",
        headers=headers,
        params={"triggerType": "suite"},
    )
    assert suite_only.status_code == 200, suite_only.text
    assert {item["runId"] for item in suite_only.json()["data"]["items"]} == set(child_ids)
    assert all(item["triggerType"] == "suite" for item in suite_only.json()["data"]["items"])

    invalid = api.get(
        f"/v1/projects/{project_id}/perf-runs",
        headers=headers,
        params={"triggerType": "unknown"},
    )
    assert invalid.status_code == 400, invalid.text


def test_project_deletion_requires_removing_perf_suites(api):
    worker_settings(api)
    _, headers = account(api, "suite-project-delete")
    project_id = project(api, headers, "suite-project-delete-project")
    suite = _suite(api, headers, project_id, "delete-blocker-suite")

    blocked = api.delete(f"/v1/projects/{project_id}", headers=headers)
    assert blocked.status_code == 409, blocked.text
    blockers = {item["resource"]: item["count"] for item in blocked.json()["data"]["blockers"]}
    assert blockers.get("perf_suites") == 1

    assert api.delete(f"/v1/perf-suites/{suite['suiteId']}", headers=headers).status_code == 200
    assert api.delete(f"/v1/projects/{project_id}", headers=headers).status_code == 200


def test_suite_sweep_repairs_newer_run_after_hundred_healthy_runs(api):
    headers, suite, case, _, _, _ = _setup(api, "suite-sweep")

    async def recover():
        async with api.app.state.test_sessions() as session:
            runs = [
                PerfSuiteRun(
                    suite_run_id=f"run-{index}",
                    suite_id=suite["suiteId"],
                    project_id=suite["projectId"],
                    suite_name=suite["name"],
                    trigger_user_id="owner",
                    status="running",
                )
                for index in range(101)
            ]
            session.add_all(runs)
            await session.flush()
            for index, run in enumerate(runs[:100]):
                child = PerfRun(
                    run_id=f"child-{index}",
                    project_id=suite["projectId"],
                    case_id=case["caseId"],
                    case_name=case["name"],
                    trigger_user_id="owner",
                    status="running",
                )
                item = PerfSuiteRunItem(
                    item_id=f"item-{index}",
                    suite_run_id=run.suite_run_id,
                    case_id=case["caseId"],
                    case_name=case["name"],
                    child_run_id=child.run_id,
                    status="running",
                )
                session.add_all([child, item])
            await session.commit()
            assert await suite_run_service(session).reconcile_active() == 1

    asyncio.run(recover())
    assert _suite_detail(api, headers, "run-100")["status"] == "completed"
    assert _suite_detail(api, headers, "run-0")["status"] == "running"


def test_perf_suite_authorizes_common_context_once(api, monkeypatch):
    from testing_agent.services import perf_run
    from testing_agent.services.integration_credentials import IntegrationCredentialCipher

    headers, suite, _, _, environment_id, connection_id = _setup(api, "suite-context")
    authorize_vars = AsyncMock(wraps=perf_run.authorized_environment_vars)
    monkeypatch.setattr(perf_run, "authorized_environment_vars", authorize_vars)
    run = _run_suite(api, headers, suite["suiteId"], environment_id, connection_id)
    authorize_vars.assert_awaited_once()
    child_ids = [item["childRunId"] for item in run["items"]]

    async def frozen_specs():
        async with api.app.state.test_sessions() as session:
            children = (
                await session.scalars(select(PerfRun).where(PerfRun.run_id.in_(child_ids)))
            ).all()
            cipher = IntegrationCredentialCipher(
                api.app.dependency_overrides[get_settings]().integration_key
            )
            return [perf_run.read_private_spec(child, cipher)[0] for child in children]

    first, second = asyncio.run(frozen_specs())
    assert first["runId"] != second["runId"]
    assert first["caseId"] != second["caseId"]
    for field in ("suiteRunId", "environment", "remoteWrite", "sprintId"):
        assert first[field] == second[field]
    assert first["sprintId"] == run["sprintId"]


def test_serial_dispatch_uses_frozen_mixed_child_capability(api):
    worker_settings(api)
    _, headers = account(api, "mixed-suite")
    pid = project(api, headers, "mixed-suite")
    suite_id = _suite(api, headers, pid)["suiteId"]
    _case(api, headers, pid, suite_id)
    created = api.post(
        f"/v1/projects/{pid}/perf-cases",
        headers=headers,
        json={"name": "mixed", "suiteId": suite_id, "yaml": mixed_case_yaml()},
    )
    assert created.status_code == 200
    run = _run_suite(
        api,
        headers,
        suite_id,
        environment(api, headers, pid),
        monitoring_connection(api, headers, pid),
    )
    first = _claim(api)
    _start(api, first["taskId"])
    _complete(api, first["taskId"], first["runId"])
    assert _claim(api) is None
    claim = api.post(
        "/internal/perf-worker/tasks/claim",
        headers=worker_headers(),
        json={"workerId": "new", "capabilities": ["perf-spec-1.1"]},
    )
    assert claim.json()["runId"] == run["items"][1]["childRunId"]


def test_suite_sweep_rolls_back_failed_candidate_and_rotates(api, monkeypatch, caplog):
    from testing_agent.services.perf_suite_run import SuiteSweepCursor

    headers, suite, _, _, _, _ = _setup(api, "suite-failure")
    advance = PerfSuiteRunService._advance_locked

    async def fail_first(self, run, items):
        if run.suite_run_id == "fault-0":
            run.status = "failed"
            await self.repository.session.flush()
            raise RuntimeError("private payload")
        return await advance(self, run, items)

    monkeypatch.setattr(PerfSuiteRunService, "_advance_locked", fail_first)

    async def recover():
        cursor = SuiteSweepCursor()
        async with api.app.state.test_sessions() as session:
            session.add_all(
                [
                    PerfSuiteRun(
                        suite_run_id=f"fault-{index}",
                        suite_id=suite["suiteId"],
                        project_id=suite["projectId"],
                        suite_name=suite["name"],
                        trigger_user_id="owner",
                        status="running",
                    )
                    for index in range(101)
                ]
            )
            await session.commit()
            service = suite_run_service(session)
            assert await service.reconcile_active(cursor) == 99
            assert await service.reconcile_active(cursor) == 1
            assert await service.reconcile_active(cursor) == 0

    asyncio.run(recover())
    assert _suite_detail(api, headers, "fault-0")["status"] == "running"
    for index in (1, 100):
        assert _suite_detail(api, headers, f"fault-{index}")["status"] == "completed"
    errors = [r for r in caplog.records if getattr(r, "suite_run_id", "") == "fault-0"]
    assert len(errors) == 2
    for record in errors:
        assert record.error_type == "RuntimeError"
        assert "fail_first" in str(record.stack_trace)
        assert "private payload" not in str(record.__dict__)
