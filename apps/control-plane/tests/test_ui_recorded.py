"""Recorded UI dispatch, independent replay and adoption across both worker gateways."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import sqlalchemy as sa
from support.project_api import account, project, requirement, seed_requirement_source
from support.project_api import api as api
from support.ui_generation_fixtures import read as ui_fixture

from testing_agent.core.config import get_settings
from testing_agent.core.errors import AppError, ErrBadRequest
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.api_environment import ApiEnvironment
from testing_agent.models.api_environment_var import ApiEnvironmentVar
from testing_agent.models.function_test_case import FunctionTestCase
from testing_agent.models.function_test_suite import FunctionTestSuite
from testing_agent.models.integration_connection import IntegrationConnection
from testing_agent.models.software_repository import SoftwareRepository
from testing_agent.models.ui_test_case_run import UiTestCaseRun
from testing_agent.models.worker_task import WorkerTask
from testing_agent.services.live_debug_cleanup import recover_ui_debug_runs
from testing_agent.services.repo_gitlab_access import RepoGitlabAccess
from testing_agent.services.repository_profile_current import RepositoryProfileCurrent
from testing_agent.services.ui_generation_contracts import validate_recorded_cases
from testing_agent.services.ui_generation_source import UiGenerationSourceService

STEPS = [
    {
        "orderNo": 1,
        "stepName": "点击",
        "keyword": "click",
        "locatorType": "xpath",
        "locatorValue": "//button",
        "continueOnFailure": False,
        "enabled": True,
    }
]
URL = "https://record.example.test"
PASSWORD = "sensitive-marker"


def run_in_app(w, action):
    async def run():
        async with w.api.app.state.test_sessions() as session:
            return await action(session)

    return asyncio.run(run())


def read(w, url):
    response = w.api.get(url, headers=w.headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def attempt_snapshot(w, result):
    async def snapshot(session):
        return (await session.get(AiGenerationAttempt, result["attemptId"])).input_snapshot_json

    return run_in_app(w, snapshot)


@pytest.fixture
def workflow(api):
    user, headers = account(api, "ui-recording")
    pid = project(api, headers)
    rid = requirement(api, headers, pid)
    w = SimpleNamespace(
        api=api,
        user=user,
        headers=headers,
        pid=pid,
        rid=rid,
        ui_base=f"/v1/requirements/{rid}/generation/ui",
    )
    config = api.post(f"/v1/requirements/{rid}/design/ui/configuration", headers=headers, json={})
    assert config.status_code == 200, config.text
    initialized = api.post(
        w.ui_base + "/candidate-chain",
        headers=headers,
        json={"taskId": config.json()["data"]["taskId"]},
    )
    assert initialized.status_code == 200, initialized.text
    return w


def prepare(w):
    async def seed(session):
        session.add(
            IntegrationConnection(
                connection_id="llm",
                user_id=w.user["userId"],
                project_id=w.pid,
                provider="llm",
                name="model",
                status="active",
                secret_json={"apiKey": "test-only"},
            )
        )
        session.add(
            FunctionTestSuite(suite_id="ui-source-suite", requirement_id=w.rid, name="功能")
        )
        await session.flush()
        session.add(
            FunctionTestCase(
                case_id="C1",
                suite_id="ui-source-suite",
                title="显示记录名称",
                content=ui_fixture("cases")[0]["content"],
            )
        )
        session.add(
            ApiEnvironment(
                project_id=w.pid, environment_id="env", kind="ui", name="演示", base_url=URL
            )
        )
        session.add(
            ApiEnvironment(project_id=w.pid, environment_id="other", kind="api", name="接口")
        )
        await session.flush()
        session.add(
            ApiEnvironmentVar(
                env_var_id="secret",
                environment_id="env",
                var_key="password",
                is_secret=True,
                secret_user_id=w.user["userId"],
                value=PASSWORD,
            )
        )
        session.add(
            FunctionTestCase(
                case_id="C2",
                suite_id="ui-source-suite",
                title="受阻",
                content=ui_fixture("cases")[0]["content"],
            )
        )
        await session.commit()

    run_in_app(w, seed)
    w.url = w.ui_base + "/recorded-runs"
    w.worker = {"X-Worker-Token": get_settings().worker_key}
    return {
        "connectionId": "llm",
        "requestId": str(uuid4()),
        "functionCaseIds": ["C1", "C2"],
        "environmentId": "env",
        "ephemeralLoginNote": "login-marker",
    }


def launch(w, body):
    r = w.api.post(w.url, headers=w.headers, json=body)
    assert r.status_code == 200, r.text
    w.attempt = r.json()["data"]["attemptId"]
    w.internal = "/internal/ai-worker/tasks/" + body["requestId"]
    assert w.api.post(w.url, headers=w.headers, json=body).json()["data"]["replayed"]
    claim = w.api.post(
        "/internal/ai-worker/tasks/claim", headers=w.worker, json={"workerId": "probe"}
    )
    assert claim.status_code == 200, claim.text
    assert claim.json()["attemptId"] == w.attempt
    started = w.api.post(
        w.internal + "/started",
        headers=w.worker,
        json={"workerId": "probe", "attemptId": w.attempt},
    )
    assert started.status_code == 204, started.text
    snapshot = w.api.get(w.internal + "/snapshot", headers=w.worker)
    assert snapshot.status_code == 200, snapshot.text
    assert PASSWORD not in snapshot.text and "login-marker" not in snapshot.text
    return snapshot.json()["run"]


def test_generic_ui_dispatch_is_rejected(workflow):
    body = prepare(workflow)
    response = workflow.api.post(
        workflow.ui_base + "/stages/ui_yaml/candidate-run",
        headers=workflow.headers,
        json={"connectionId": body["connectionId"], "requestId": body["requestId"]},
    )
    assert response.status_code == 400, response.text
    # The rejected request must not reserve the worker identity.
    launch(workflow, body)


def test_recorded_dispatch_validation_and_replay(workflow):
    w = workflow
    body = prepare(w)
    for change in [
        {"functionCaseIds": []},
        {"functionCaseIds": ["C1", "C1"]},
        {"functionCaseIds": ["unknown"]},
        {"environmentId": "other"},
        {"writeMode": "unsafe"},
        {"sourceRepositoryId": "frontend"},
    ]:
        rejected = w.api.post(w.url, headers=w.headers, json={**body, **change})
        assert rejected.status_code >= 400, rejected.text
    run = launch(w, body)
    assert run["uiWorkflowVersion"] == "ui_recorded/1.0"
    assert run["writeMode"] == "read_only" and not run.get("sourceRepository")
    assert run["variables"] == [{"name": "password", "description": "", "isSecret": True}]
    assert w.api.get(run["uiSurfaceBrowserUrl"], headers=w.worker).json() == {
        "url": URL,
        "loginNote": "login-marker",
    }
    assert w.api.post(run["uiEnvVariablesResolveUrl"], json={"names": []}).status_code in {401, 403}
    variables = w.api.post(
        run["uiEnvVariablesResolveUrl"],
        headers=w.worker,
        json={"names": ["baseUrl", "password", "missing"]},
    )
    assert variables.json() == {
        "values": {"password": PASSWORD, "baseUrl": URL},
        "missing": ["missing"],
        "secretNames": ["password"],
    }, variables.text
    endpoint = run["uiDraftReplayUrl"]
    draft = {"attemptId": w.attempt, "functionCaseId": "C1", "caseName": "点击", "stepsJson": STEPS}
    for change in [
        {"attemptId": "other"},
        {"functionCaseId": "other"},
        {"stepsJson": [{}]},
        {"stepsJson": [{**STEPS[0], "locatorValue": "{{missing}}"}]},
    ]:
        rejected = w.api.post(endpoint, headers=w.worker, json={**draft, **change})
        assert rejected.status_code >= 400, rejected.text
    result = w.api.post(endpoint, headers=w.worker, json=draft)
    assert result.status_code == 200, result.text
    run_id = result.json()["runId"]
    task = result.json()["workerTaskId"]
    poll = endpoint + "/" + run_id
    assert w.api.get(poll, headers=w.worker).json()["status"] == "pending"
    ui = "/internal/ui-worker/tasks/"
    claimed = w.api.post(ui + "claim", headers=w.worker, json={"workerId": "ui"})
    assert claimed.status_code == 200 and claimed.json()["taskId"] == task, claimed.text
    ui += task
    snap = w.api.get(ui + "/snapshot", headers=w.worker)
    assert snap.status_code == 200, snap.text
    assert snap.json()["caseRun"]["case"]["caseId"] is None
    event = {"workerId": "ui", "runId": run_id}
    assert w.api.post(ui + "/started", headers=w.worker, json=event).status_code == 204
    flow = "/internal/ui-runs/" + run_id + "/variables:"
    identity = {"workerId": "ui", "taskId": task}
    resolved = w.api.post(
        flow + "resolve", headers=w.worker, json={**identity, "names": ["password"]}
    )
    assert resolved.json()["values"]["password"] == PASSWORD, resolved.text
    writes = w.api.post(
        flow + "write",
        headers=w.worker,
        json={
            **identity,
            "items": [
                {"name": "password", "value": "changed"},
                {"name": "created", "value": "draft"},
            ],
        },
    )
    assert writes.status_code == 200, writes.text
    assert writes.json()["results"][1]["created"]
    steps = [
        {
            "orderNo": 1,
            "status": "success",
            "usedVariables": [{"name": "password", "value": PASSWORD, "secret": True}],
        }
    ]
    progress = w.api.post(ui + "/steps", headers=w.worker, json={**event, "stepResults": steps})
    assert progress.status_code == 204, progress.text
    completed = w.api.post(
        ui + "/completed",
        headers=w.worker,
        json={**event, "status": "success", "durationMs": 61, "stepResults": steps},
    )
    assert completed.status_code == 204, completed.text
    detail = w.api.get(poll, headers=w.worker)
    assert detail.json()["status"] == "success" and detail.json()["durationMs"] == 61, detail.text
    assert PASSWORD not in detail.text and detail.json()["usedVariables"][0]["masked"]

    async def verify(session):
        assert (
            await session.scalars(
                sa.select(ApiEnvironmentVar.value).where(ApiEnvironmentVar.environment_id == "env")
            )
        ).all() == [PASSWORD]
        row = await session.scalar(sa.select(UiTestCaseRun).where(UiTestCaseRun.run_id == run_id))
        assert row.case_id is None and len(row.variable_writes_json) == 2
        assert await recover_ui_debug_runs(session) == 0
        row.snapshot_json = {**row.snapshot_json, "aiAttemptId": "other"}
        await session.commit()

    run_in_app(w, verify)
    assert w.api.get(poll, headers=w.worker).status_code == 404

    async def expire(session):
        worker = await session.scalar(sa.select(WorkerTask).where(WorkerTask.task_id == task))
        worker.finished_at = datetime.now(UTC) - timedelta(days=2)
        await session.commit()
        assert await recover_ui_debug_runs(session) == 1
        assert not await session.scalar(
            sa.select(UiTestCaseRun).where(UiTestCaseRun.run_id == run_id)
        )

    run_in_app(w, expire)

    async def lose_lease(session):
        ai = await session.scalar(
            sa.select(WorkerTask).where(WorkerTask.task_id == body["requestId"])
        )
        ai.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()

    run_in_app(w, lose_lease)
    assert w.api.post(endpoint, headers=w.worker, json=draft).status_code == 409
    assert (
        w.api.post(
            run["uiEnvVariablesResolveUrl"], headers=w.worker, json={"names": ["password"]}
        ).status_code
        == 409
    )


def test_recorded_repository_pin(workflow, monkeypatch):
    w = workflow
    body = prepare(w)
    seed_requirement_source(w.api, w.rid)

    async def repository(session):
        session.add(
            SoftwareRepository(
                software_repository_id="binding",
                project_id=w.pid,
                name="frontend",
                description="",
                base_path="",
                repository_project_id="frontend",
                repository_group_id="group",
                repository_instance_key="test",
                repository_path="team/frontend",
                repository_name="frontend",
                repository_instance_url="https://git.example.test",
                version=1,
                created_by_user_id=w.user["userId"],
            )
        )
        await session.commit()

    run_in_app(w, repository)
    profile = SimpleNamespace(
        candidate_id="profile",
        snapshot_id="pin",
        profile={"repositories": [{"repositoryId": "frontend", "role": "frontend"}]},
        bindings=[
            {
                "bindingId": "binding",
                "repositoryId": "frontend",
                "instanceUrl": "https://git.example.test",
                "branch": "main",
                "headCommit": "sha",
            }
        ],
    )
    monkeypatch.setattr(RepositoryProfileCurrent, "read", AsyncMock(return_value=profile))
    monkeypatch.setattr(RepositoryProfileCurrent, "lock_verified", AsyncMock(return_value=profile))
    monkeypatch.setattr(
        UiGenerationSourceService,
        "resolve_binding_access",
        AsyncMock(return_value=RepoGitlabAccess("git", "https://git.example.test", "test")),
    )
    monkeypatch.setattr(
        UiGenerationSourceService,
        "_project",
        AsyncMock(
            return_value={
                "cloneUrl": "https://git.example.test/team/frontend.git",
                "pathWithNamespace": "team/frontend",
            }
        ),
    )
    body.update(
        sourceRepositoryId="frontend",
        sourceProfileCandidateId=profile.candidate_id,
        writeMode="allow_write",
    )
    bad = w.api.post(w.url, headers=w.headers, json={**body, "sourceProfileCandidateId": "wrong"})
    assert bad.status_code >= 400
    response = w.api.post(w.url, headers=w.headers, json=body)
    assert response.status_code == 200, response.text
    snapshot = attempt_snapshot(w, response.json()["data"])
    assert snapshot["source"]["sourceRepository"]["commit"]
    assert snapshot["source"]["writeMode"] == "allow_write"
    assert snapshot["source"]["uiWorkflowVersion"] == "ui_recorded/1.0"


def finish(w, rows, *, published=()):
    metadata = {
        "schemaVersion": "ui_recorded_cases/1.0",
        "environmentId": "env",
        "environmentName": "演示",
        "baseUrl": URL,
        "writeMode": "read_only",
        "sourceRepository": None,
        "cases": rows,
    }
    items = [
        {"name": row["name"], "stepsJson": row["stepsJson"], "orderNo": i, "enabled": True}
        for i, row in enumerate(published, 1)
    ]
    completed = w.api.post(
        w.internal + "/completed",
        headers=w.worker,
        json={
            "workerId": "probe",
            "attemptId": w.attempt,
            "status": "success",
            "configJson": json.dumps({"uiRecordedCases": metadata}),
            "outputYaml": json.dumps(items),
            "resultSummaryJson": {"caseCount": len(items)},
        },
    )
    assert completed.status_code == 204, completed.text

    async def cleared(session):
        attempt = await session.get(AiGenerationAttempt, w.attempt)
        assert attempt.ui_browser_credentials is None

    run_in_app(w, cleared)
    endpoint = w.ui_base + "/stages/ui_yaml/candidates"
    candidate = read(w, endpoint)["items"][0]
    detail = read(w, endpoint + "/" + candidate["candidateId"])
    assert detail["uiRecordedCases"] == metadata
    return candidate


@pytest.mark.parametrize(
    ("status", "coverage", "replay"),
    [
        ("verified", "full", {"status": "success"}),
        ("suspected_defect", "full", {"status": "failed"}),
        ("suspected_defect", "partial", None),
    ],
)
def test_recorded_retry_and_import(workflow, status, coverage, replay):
    w = workflow
    launch(w, prepare(w))
    assertion = {
        **STEPS[0],
        "orderNo": 2,
        "stepName": "检查记录名称",
        "keyword": "assert_text",
        "locatorValue": "//h1",
        "operationValue": "记录名称",
        "comparator": "eq",
    }
    recording = {
        "functionCaseId": "C1",
        "functionCaseTitle": "显示记录名称",
        "module": "记录",
        "name": "点击",
        "status": status,
        "coverage": coverage,
        "limitations": [],
        "replay": replay,
        "stepsJson": [*STEPS, assertion],
    }
    blocked = {"functionCaseId": "C2", "status": "blocked", "coverage": "excluded"}
    candidate = finish(w, [recording, blocked], published=[recording])
    stage = w.ui_base + "/stages/ui_yaml"
    response = w.api.post(
        stage + "/adoption",
        headers=w.headers,
        json={
            "action": "adopt",
            "candidateId": candidate["candidateId"],
            "expectedCandidateToken": candidate["candidateToken"],
            "expectedAttemptId": candidate["currentAttemptId"],
            "expectedCurrentToken": read(w, stage + "/current")["currentToken"],
            "requestId": str(uuid4()),
        },
    )
    assert response.status_code == 200, response.text
    token = response.json()["data"]["contentToken"]
    current = w.ui_base + "/stages/ui_yaml/current"
    assert read(w, current)["uiRecordedCases"]["cases"] == [recording, blocked]
    preview = w.api.post(
        current + "/import/preview",
        headers=w.headers,
        json={"expectedCurrentToken": token, "selectedCaseNames": ["点击"]},
    )
    assert preview.status_code == 200, preview.text
    item = preview.json()["data"]["uiImportItems"][0]
    assert item["softwareRepositoryId"] is None
    assert item["bindings"][0]["functionCaseId"] == "C1"
    assert item["bindings"][0]["coverage"] == coverage
    data = preview.json()["data"]
    imported = w.api.post(
        current + "/import",
        headers=w.headers,
        json={
            "requestId": str(uuid4()),
            "expectedCurrentToken": token,
            "expectedLineageHash": data["fullLineageHash"],
            "previewToken": data["previewToken"],
            "selectedCaseNames": ["点击"],
        },
    )
    assert imported.status_code == 200 and imported.json()["data"]["imported"], imported.text
    saved = read(w, "/v1/ui-test-cases/" + imported.json()["data"]["changedCaseIds"][0])
    assert saved["functionLinks"][0]["source"] == "generated"
    assert saved["functionLinks"][0]["coverage"] == coverage
    assert saved["stepsJson"][1]["operationValue"] == assertion["operationValue"]
    assert not saved.get("softwareRepositoryId")
    retry = w.url + "/" + candidate["candidateId"] + "/retry-cases"
    request = {
        "connectionId": "llm",
        "requestId": str(uuid4()),
        "functionCaseIds": ["C2"],
        "expectedCandidateToken": candidate["candidateToken"],
    }
    for overrides in ({"expectedCandidateToken": "bad"}, {"functionCaseIds": ["other"]}):
        assert (
            w.api.post(retry, headers=w.headers, json={**request, **overrides}).status_code >= 400
        )
    retried = w.api.post(retry, headers=w.headers, json=request)
    assert retried.status_code == 200, retried.text
    snapshot = attempt_snapshot(w, retried.json()["data"])
    for section in ("source", "config"):
        assert snapshot[section]["preservedCases"] == [recording]
        assert snapshot[section]["retryCaseIds"] == ["C2"]


def test_recorded_all_blocked(workflow):
    w = workflow
    body = prepare(w)
    del body["ephemeralLoginNote"]
    run = launch(w, body)
    assert "uiSurfaceBrowserUrl" not in run
    finish(
        w,
        [
            {"functionCaseId": "C1", "status": "suspected_defect", "coverage": "excluded"},
            {"functionCaseId": "C2", "status": "blocked"},
        ],
    )


@pytest.fixture
def recorded_artifact():
    source = {
        "functionalCases": [{"caseId": "C1"}],
        "environmentId": "env",
        "writeMode": "read_only",
    }
    row = {
        "name": "点击",
        "stepsJson": STEPS,
        "functionCaseId": "C1",
        "functionCaseTitle": "显示记录名称",
        "status": "suspected_defect",
        "coverage": "full",
    }
    artifact = {
        "schemaVersion": "ui_recorded_cases/1.0",
        "environmentId": "env",
        "writeMode": "read_only",
        "cases": [row],
    }
    return source, artifact


@pytest.mark.parametrize("status", ["blocked", "suspected_defect"])
def test_excluded_recording_cannot_contribute_yaml(recorded_artifact, status):
    source, artifact = recorded_artifact
    row = artifact["cases"][0]
    row.update(status=status, coverage="excluded")
    item = {"name": row["name"], "stepsJson": row["stepsJson"]}
    assert validate_recorded_cases(source, artifact, "[]") == artifact
    with pytest.raises(AppError) as error:
        validate_recorded_cases(source, artifact, json.dumps([item]))
    assert error.value.code == ErrBadRequest.code


@pytest.mark.parametrize("change", [{"stepsJson": []}, {"name": ""}, {"functionCaseTitle": ""}])
def test_complete_mismatch_requires_valid_recording(recorded_artifact, change):
    source, artifact = recorded_artifact
    row = artifact["cases"][0]
    row.update(change)
    item = {"name": row["name"], "stepsJson": row["stepsJson"]}
    with pytest.raises(AppError):
        validate_recorded_cases(source, artifact, json.dumps([item]))


def test_complete_mismatch_cannot_reuse_a_published_name(recorded_artifact):
    source, artifact = recorded_artifact
    row = artifact["cases"][0]
    source["functionalCases"].append({"caseId": "C2"})
    artifact["cases"].append({**row, "functionCaseId": "C2"})
    with pytest.raises(AppError):
        validate_recorded_cases(
            source, artifact, json.dumps([{"name": "点击", "stepsJson": STEPS}])
        )


def test_recorded_import_filters_ineligible_rows_and_uses_recorded_bindings():

    from testing_agent.services.ui_generate_import import frozen_ui_items

    row = {
        "name": "通过",
        "module": "登录",
        "functionCaseId": "C1",
        "functionCaseTitle": "标题",
        "status": "partial",
        "replay": {"status": "success"},
        "coverage": "partial",
        "limitations": ["未校验国际化", "未校验权限"],
    }
    cases = [
        row,
        {**row, "name": "失败", "replay": {"status": "failed"}},
        {**row, "name": "阻塞", "status": "blocked"},
        {**row, "name": "排除", "coverage": "excluded"},
        {**row, "name": "缺步骤", "status": "suspected_defect", "stepsJson": []},
        {
            **row,
            "name": "中途停止",
            "status": "suspected_defect",
            "coverage": "excluded",
            "stepsJson": STEPS,
        },
    ]
    recorded = {"cases": cases, "sourceRepository": {"softwareRepositoryId": "repo"}}
    source = SimpleNamespace(
        source_snapshot={"config": {"uiRecordedCases": recorded}},
        content=json.dumps([{"name": c["name"], "stepsJson": STEPS} for c in cases]),
    )
    items = frozen_ui_items(source, None)
    assert len(items) == 1 and items[0]["module"] == "登录"
    assert items[0]["softwareRepositoryId"] == "repo"
    assert items[0]["bindings"] == [
        {
            "functionCaseId": "C1",
            "functionCaseTitle": "标题",
            "coverage": "partial",
            "limitations": "未校验国际化；未校验权限",
        }
    ]
    recorded["cases"] = cases[1:]
    source.content = "[]"
    assert frozen_ui_items(source, None) == []
