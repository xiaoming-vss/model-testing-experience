"""HTTP workflow from trial candidates to adoption and formal import."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from functools import partial
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import sqlalchemy as sa
import yaml as yaml_module
from support.memory_storage import Storage
from support.mysql_initialization import mysql  # noqa: F401
from support.order_api import make_order
from support.project_api import account, project, project_api_session, requirement
from support.requirement_versions import material_artifact, points_artifact, scope_artifact
from support.ui_generation_fixtures import FIXTURES as UI_FIXTURES
from support.ui_generation_fixtures import read as ui_fixture

from testing_agent.api.deps_common import get_file_service
from testing_agent.core.errors import ErrBadRequest, dynamic_error
from testing_agent.domain.historical_test_case_artifacts import (
    VERIFICATION_RUN_RESULT,
    verification_run_header,
)
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.ai_generation_stage import AiGenerationStage
from testing_agent.models.function_test_case import FunctionTestCase
from testing_agent.models.function_test_suite import FunctionTestSuite
from testing_agent.models.generation_candidates import (
    AiGenerationCandidate,
    AiGenerationStageContent,
)
from testing_agent.models.integration_connection import IntegrationConnection
from testing_agent.models.requirement import Requirement
from testing_agent.models.software_repository import SoftwareRepository
from testing_agent.models.stored_file import StoredFile
from testing_agent.models.ui_test_suite import UiTestSuite
from testing_agent.models.worker_task import WorkerTask
from testing_agent.services.generation_dispatch_application import CandidateDispatchApplication
from testing_agent.services.repo_gitlab_access import RepoGitlabAccess
from testing_agent.services.repository_profile import RepositoryProfileService
from testing_agent.services.requirement_material_source import (
    material_reference_fields,
    material_source,
)
from testing_agent.services.service_instance import instance_key
from testing_agent.services.stage_storage.authorization import DirectWorkerAuthority
from testing_agent.services.stage_storage.payload import worker_payloads
from testing_agent.services.stage_storage.worker import StageWorkerTransitions
from testing_agent.services.ui_element import UiElementService
from testing_agent.services.ui_generation_contracts import validate_ui_output
from testing_agent.services.ui_generation_source import UiGenerationSourceService

DOCUMENT = b"verified document"
CASES_YAML = "cases:\n  - case_id: graph-case\n    title: example\n"
GRAPH = {"schema_version": "2.0", "main_paths": [], "edges": []}
GITLAB_PROJECT = {
    "cloneUrl": "https://gitlab.example.com/team/frontend.git",
    "pathWithNamespace": "team/frontend",
}


async def with_session(app, action):
    """Await ``action`` with an application session; safe inside a running event loop."""
    async with app.state.test_sessions() as session:
        return await action(session)


def in_session(app, action):
    """``with_session`` for synchronous test code, on an event loop of its own."""
    return asyncio.run(with_session(app, action))


@pytest.fixture
def api(tmp_path, monkeypatch, request):
    database = (
        request.getfixturevalue("mysql") if getattr(request, "param", None) == "mysql" else None
    )
    yield from project_api_session(tmp_path, monkeypatch, database=database)


@pytest.fixture
def workflow(api, monkeypatch):
    """A requirement with a stored document and a model, and its two candidate chains started."""
    user, headers = account(api, "workflow-complete")
    pid = project(api, headers)
    rid = requirement(api, headers, pid)
    digest = sha256(DOCUMENT).hexdigest()
    files = SimpleNamespace(settings=SimpleNamespace(bucket="bucket"), storage=Storage(DOCUMENT))
    monkeypatch.setitem(api.app.dependency_overrides, get_file_service, lambda: files)

    async def seed(session):
        req = await session.scalar(sa.select(Requirement).where(Requirement.requirement_id == rid))
        req.document_type, req.document_file_id = "docx", "document"
        req.document_filename, req.document_hash = "requirement.docx", digest
        session.add(
            StoredFile(
                file_id="document",
                project_id=pid,
                uploaded_by=user["userId"],
                filename="requirement.docx",
                content_type="application/octet-stream",
                size=len(DOCUMENT),
                sha256=digest,
                bucket="bucket",
                object_key="document",
                staging_key="",
                status="attached",
                purpose="requirement",
                resource_type="requirement",
                resource_id=rid,
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )
        session.add(
            IntegrationConnection(
                connection_id="llm",
                user_id=user["userId"],
                project_id=pid,
                provider="llm",
                name="model",
                status="active",
                secret_json={"apiKey": "test-only"},
            )
        )
        await session.commit()

    in_session(api.app, seed)
    bases = {
        kind: f"/v1/requirements/{rid}/generation/{kind}"
        for kind in ("requirement_analysis", "function")
    }
    for kind in bases:
        config = api.post(
            f"/v1/requirements/{rid}/design/{kind}/configuration", headers=headers, json={}
        )
        assert config.status_code == 200, config.text
        initialized = api.post(
            bases[kind] + "/candidate-chain",
            headers=headers,
            json={"taskId": config.json()["data"]["taskId"]},
        )
        assert initialized.status_code == 200, initialized.text
    return SimpleNamespace(
        api=api,
        headers=headers,
        user=user,
        pid=pid,
        rid=rid,
        files=files,
        bases=bases,
        profile_base=f"/v1/requirements/{rid}/repository-profile",
        ui_base=f"/v1/requirements/{rid}/generation/ui",
    )


def read(workflow, url, **kwargs):
    """``GET`` as the owner; returns the data of a successful response."""
    response = workflow.api.get(url, headers=workflow.headers, **kwargs)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def run_in_app(workflow, action):
    return in_session(workflow.api.app, action)


# ---- the function chain over HTTP ----


def launch(workflow, kind, stage, selections=None):
    """Run ``stage`` on ``selections`` as a trial, or in current mode without them."""
    body = {
        "connectionId": "llm",
        "requestId": str(uuid4()),
        "generationMode": "trial" if selections is not None else "current",
    }
    if selections is not None:
        body["sourceSelections"] = selections
    response = workflow.api.post(
        f"{workflow.bases[kind]}/stages/{stage}/candidate-run",
        headers=workflow.headers,
        json=body,
    )
    assert response.status_code == 200, response.text
    return body, response.json()["data"]


def complete(workflow, kind, stage_name, request, result, output, fmt="json"):
    """Let the worker complete the run with ``output``; returns the candidate it produced."""
    task_type = (
        "requirement_analysis" if kind == "requirement_analysis" else "functional_case_generate"
    )

    async def emit(session):
        stage = await session.scalar(
            sa.select(AiGenerationStage)
            .join(AiGenerateTask, AiGenerateTask.task_id == AiGenerationStage.task_id)
            .where(
                AiGenerateTask.requirement_id == workflow.rid,
                AiGenerateTask.task_type == task_type,
                AiGenerationStage.stage == stage_name,
            )
        )
        await StageWorkerTransitions(session).completed(
            stage.id,
            result["attemptId"],
            request["requestId"],
            content=json.dumps(output, ensure_ascii=False) if fmt == "json" else output,
            output_format=fmt,
            output_context=None,
        )
        await session.commit()

    run_in_app(workflow, emit)
    candidates = read(workflow, f"{workflow.bases[kind]}/stages/{stage_name}/candidates")
    return next(
        item for item in candidates["items"] if item["currentAttemptId"] == result["attemptId"]
    )


def source(candidate, kind, stage):
    """Selection of ``candidate`` as a source of the next stage."""
    return {
        "chainKind": kind,
        "stage": stage,
        "sourceKind": "candidate",
        "candidateId": candidate["candidateId"],
        "snapshotId": candidate["snapshotId"],
        "expectedCandidateToken": candidate["candidateToken"],
    }


def adopt(workflow, candidate, kind, stage):
    """Check and adopt ``candidate`` into its stage; returns the content token of the slot."""
    url = f"{workflow.bases[kind]}/stages/{stage}"
    current = read(workflow, url + "/current")
    body = {
        "action": "adopt",
        "candidateId": candidate["candidateId"],
        "expectedCandidateToken": candidate["candidateToken"],
        "expectedAttemptId": candidate["currentAttemptId"],
        "expectedCurrentToken": current["currentToken"],
        "requestId": str(uuid4()),
    }
    preflight = workflow.api.post(url + "/adoption/check", headers=workflow.headers, json=body)
    assert preflight.status_code == 200 and preflight.json()["data"]["canAdopt"], preflight.text
    adopted = workflow.api.post(url + "/adoption", headers=workflow.headers, json=body)
    assert adopted.status_code == 200, adopted.text
    return adopted.json()["data"]["contentToken"]


def trial_points(workflow):
    """Extract the material, analyze it and name its test points, all as trials."""
    req, run = launch(workflow, "requirement_analysis", "extracting_text")
    material = complete(
        workflow, "requirement_analysis", "extracting_text", req, run, material_artifact()
    )
    req, run = launch(
        workflow,
        "function",
        "requirement_analysis",
        [source(material, "requirement_analysis", "extracting_text")],
    )
    analysis = complete(workflow, "function", "requirement_analysis", req, run, scope_artifact())
    req, run = launch(
        workflow,
        "function",
        "case_names",
        [source(analysis, "function", "requirement_analysis")],
    )
    points = complete(workflow, "function", "case_names", req, run, points_artifact())
    return SimpleNamespace(material=material, analysis=analysis, points=points)


def trial_cases(workflow, branch, points):
    """Write the detailed cases from the analysis and ``points`` as a trial."""
    req, run = launch(
        workflow,
        "function",
        "detailed_cases",
        [
            source(branch.analysis, "function", "requirement_analysis"),
            source(points, "function", "case_names"),
        ],
    )
    return complete(workflow, "function", "detailed_cases", req, run, CASES_YAML, "yaml")


def adopt_branch(workflow, branch):
    """Adopt the material, the analysis, the points and the cases of ``branch``.

    Returns the content token of the adopted cases.
    """
    adopt(workflow, branch.material, "requirement_analysis", "extracting_text")
    adopt(workflow, branch.analysis, "function", "requirement_analysis")
    adopt(workflow, branch.points, "function", "case_names")
    return adopt(workflow, branch.cases, "function", "detailed_cases")


def adopted_cases(workflow):
    """Generate the trial branch of the requirement and adopt all of it; returns branch, token."""
    branch = trial_points(workflow)
    branch.cases = trial_cases(workflow, branch, branch.points)
    return branch, adopt_branch(workflow, branch)


def points_revision(workflow, candidate, instruction="补充边界条件"):
    """URL and body of a revision of the case-names ``candidate``."""
    url = (
        workflow.bases["function"]
        + f"/stages/case_names/candidates/{candidate['candidateId']}/revision"
    )
    body = {
        "expectedCandidateToken": candidate["candidateToken"],
        "expectedAttemptId": candidate["currentAttemptId"],
        "connectionId": "llm",
        "instruction": instruction,
        "requestId": str(uuid4()),
    }
    return url, body


async def replace_document_row(session, workflow, content):
    """Replace the stored requirement document and its hash, as an editor would."""
    requirement_row = await session.scalar(
        sa.select(Requirement).where(Requirement.requirement_id == workflow.rid)
    )
    file_row = await session.scalar(sa.select(StoredFile).where(StoredFile.file_id == "document"))
    requirement_row.document_hash = sha256(content).hexdigest()
    file_row.sha256, file_row.size = sha256(content).hexdigest(), len(content)
    await session.commit()
    workflow.files.storage.data = content


def replace_document(workflow, content):
    run_in_app(workflow, partial(replace_document_row, workflow=workflow, content=content))


async def set_slot_token(session, source_candidate_id, token):
    """Replace the slot token of the stage whose source is ``source_candidate_id``."""
    await session.execute(
        sa.update(AiGenerationStageContent)
        .where(AiGenerationStageContent.source_candidate_id == source_candidate_id)
        .values(content_token=token)
    )
    await session.commit()


async def set_surface_token(session, candidate_id, token):
    """Replace the token of a UI surface candidate."""
    await session.execute(
        sa.update(AiGenerationCandidate)
        .where(AiGenerationCandidate.candidate_id == candidate_id)
        .values(candidate_token=token)
    )
    await session.commit()


async def set_case_title(session, title):
    """Edit the function case a UI surface is generated from."""
    await session.execute(
        sa.update(FunctionTestCase).where(FunctionTestCase.case_id == "C1").values(title=title)
    )
    await session.commit()


def project_read_that(workflow, action):
    """``_project`` replacement that runs ``action`` while the repository is being read."""

    async def resolve(*args):
        await with_session(workflow.api.app, action)
        return dict(GITLAB_PROJECT)

    return resolve


def head_read_that(workflow, action):
    """``resolve_latest_commit`` replacement that runs ``action`` while the head is checked."""

    async def resolve(*args):
        await with_session(workflow.api.app, action)
        return "commit-b"

    return resolve


def requirement_sprint(workflow):
    async def load(session):
        row = await session.scalar(
            sa.select(Requirement).where(Requirement.requirement_id == workflow.rid)
        )
        return row.sprint_id

    return run_in_app(workflow, load)


def imported_case_count(workflow):
    async def count(session):
        return await session.scalar(
            sa.select(sa.func.count())
            .select_from(FunctionTestCase)
            .where(FunctionTestCase.title == "example")
        )

    return run_in_app(workflow, count)


# ---- the repository profile ----


async def profile_snapshot(self, task, run_id, worker_id, instruction, **kwargs):
    """Profile of a run: one frontend repository reached through a private GitLab connection."""
    current = kwargs["current_material"]
    return {
        "taskId": task.task_id,
        "taskType": task.task_type,
        "requirementId": task.requirement_id,
        "requirement": {"documentContent": material_source(current)},
        "bindings": [
            {
                "bindingId": "frontend-binding",
                "softwareRepositoryId": "frontend-binding",
                "repositoryId": "frontend",
                "instanceUrl": "https://gitlab.example.com",
                "pathWithNamespace": "team/frontend",
                "branch": "main",
                "headCommit": "commit-a",
                "cloneUrl": "https://private.example/repo",
                "connectionId": "private-connection",
            }
        ],
        **material_reference_fields(current),
    }


def run_profile(workflow, monkeypatch, *, snapshot=profile_snapshot):
    """Create and run a repository-profile task and complete it; returns the candidates."""
    monkeypatch.setattr(RepositoryProfileService, "build_snapshot", snapshot)
    task = workflow.api.post(
        f"/v1/projects/{workflow.pid}/repository-profile-tasks",
        headers=workflow.headers,
        json={"requirementId": workflow.rid},
    )
    assert task.status_code == 200, task.text
    run = workflow.api.post(
        f"/v1/repository-profile-tasks/{task.json()['data']['taskId']}/run",
        headers=workflow.headers,
        json={"connectionId": "llm"},
    )
    assert run.status_code == 200, run.text

    async def complete_profile(session):
        attempt = await session.scalar(
            sa.select(AiGenerationAttempt).where(
                AiGenerationAttempt.execution_id == run.json()["data"]["runId"]
            )
        )
        await StageWorkerTransitions(session).completed(
            attempt.stage_id,
            attempt.id,
            attempt.worker_task_id,
            content=json.dumps(
                {
                    "repositories": [
                        {
                            "repositoryId": "frontend",
                            "pathWithNamespace": "team/frontend",
                            "role": "frontend",
                            "responsibilitySummary": "ui",
                            "techStack": [],
                            "keyPaths": [],
                            "confidence": 0.9,
                            "evidence": [],
                        }
                    ],
                    "overallSummary": "profile",
                }
            ),
            output_format="json",
            output_context=None,
        )
        await session.commit()

    run_in_app(workflow, complete_profile)
    return read(workflow, workflow.profile_base + "/candidates")


def profile_adoption(candidate, expected_current_token):
    return {
        "action": "adopt",
        "candidateId": candidate["candidateId"],
        "expectedCandidateToken": candidate["candidateToken"],
        "expectedAttemptId": candidate["currentAttemptId"],
        "expectedCurrentToken": expected_current_token,
        "requestId": str(uuid4()),
    }


def adopt_profile(workflow, candidate):
    """Adopt the profile ``candidate`` while its slot is empty; returns the request and result."""
    current = read(workflow, workflow.profile_base + "/current")
    body = profile_adoption(candidate, current["currentToken"])
    response = workflow.api.post(
        workflow.profile_base + "/current/adopt", headers=workflow.headers, json=body
    )
    assert response.status_code == 200, response.text
    return body, response.json()["data"]


def source_options(workflow):
    """Raw response of the UI source options, to check what they expose."""
    return workflow.api.get(
        f"/v1/requirements/{workflow.rid}/generation/ui/source-options", headers=workflow.headers
    )


def add_viewer(workflow):
    """Give a viewer read access to the project; returns the viewer's headers."""
    _, viewer = account(workflow.api, "profile-viewer")
    added = workflow.api.post(
        f"/v1/projects/{workflow.pid}/members",
        headers=workflow.headers,
        json={"name": "profile-viewer", "role": "viewer"},
    )
    assert added.status_code == 200, added.text
    return viewer


# ---- UI generation ----


def patch_ui_source(monkeypatch):
    """GitLab lookups of UI generation resolve to one frontend repository at ``commit-b``."""
    monkeypatch.setattr(
        UiGenerationSourceService,
        "resolve_binding_access",
        AsyncMock(
            return_value=RepoGitlabAccess("ui-connection", "https://gitlab.example.com", "test")
        ),
    )
    monkeypatch.setattr(
        UiGenerationSourceService, "_project", AsyncMock(return_value=dict(GITLAB_PROJECT))
    )
    monkeypatch.setattr(
        UiGenerationSourceService, "resolve_latest_commit", AsyncMock(return_value="commit-b")
    )


async def seed_ui_source(session, workflow):
    """The frontend repository and the requirement case UI generation works from."""
    session.add(
        SoftwareRepository(
            software_repository_id="frontend-binding",
            project_id=workflow.pid,
            name="frontend",
            description="",
            base_path="",
            repository_project_id="frontend",
            repository_group_id="group",
            repository_instance_key=instance_key("https://gitlab.example.com"),
            repository_path="team/frontend",
            repository_name="frontend",
            repository_instance_url="https://gitlab.example.com",
            version=1,
            created_by_user_id=workflow.user["userId"],
        )
    )
    session.add(
        FunctionTestSuite(suite_id="ui-source-suite", requirement_id=workflow.rid, name="功能")
    )
    session.add(
        UiTestSuite(
            suite_id="ui-target-suite",
            project_id=workflow.pid,
            requirement_id=workflow.rid,
            name="UI",
        )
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
    await session.commit()


def ui_ready(workflow, monkeypatch):
    """Everything UI generation needs: adopted cases and profile, a repository and a UI chain.

    Returns the adopted profile candidate and the adoption result.
    """
    adopted_cases(workflow)
    candidate = run_profile(workflow, monkeypatch)["items"][0]
    _, adoption = adopt_profile(workflow, candidate)
    patch_ui_source(monkeypatch)
    run_in_app(workflow, partial(seed_ui_source, workflow=workflow))
    config = workflow.api.post(
        f"/v1/requirements/{workflow.rid}/design/ui/configuration",
        headers=workflow.headers,
        json={},
    )
    assert config.status_code == 200, config.text
    initialized = workflow.api.post(
        workflow.ui_base + "/candidate-chain",
        headers=workflow.headers,
        json={"taskId": config.json()["data"]["taskId"]},
    )
    assert initialized.status_code == 200, initialized.text
    workflow.ui_task_id = config.json()["data"]["taskId"]
    workflow.bases["ui"] = workflow.ui_base
    return SimpleNamespace(candidate=candidate, adoption=adoption, viewer=add_viewer(workflow))


def ui_launch(workflow, stage, **extra):
    """Run a UI stage as the owner; returns the body and the raw response."""
    body = {"connectionId": "llm", "requestId": str(uuid4()), **extra}
    response = workflow.api.post(
        f"{workflow.ui_base}/stages/{stage}/candidate-run", headers=workflow.headers, json=body
    )
    return body, response


def ui_complete(workflow, stage, body, response, fixture, *, yaml=False):
    """Validate ``fixture`` against the run, complete it and return its UI candidate."""
    if yaml:
        content = yaml_module.safe_load((UI_FIXTURES / (fixture + ".yaml")).read_text())
        content[0]["stepsJson"][0].update(locatorType="css", locatorValue="#name")
        content[0]["stepsJson"][0].pop("missingFields", None)
        output = yaml_module.safe_dump(content, allow_unicode=True)
    else:
        output = json.dumps(ui_fixture(fixture), ensure_ascii=False)

    async def emit(session):
        attempt = await session.get(AiGenerationAttempt, response.json()["data"]["attemptId"])
        validate_ui_output(
            SimpleNamespace(snapshot_json=attempt.input_snapshot_json["source"]), stage, output
        )
        await StageWorkerTransitions(session).completed(
            attempt.stage_id,
            attempt.id,
            body["requestId"],
            content=output,
            output_format="yaml" if yaml else "json",
            output_context=None,
        )
        await session.commit()

    run_in_app(workflow, emit)
    listing = read(workflow, f"{workflow.ui_base}/stages/{stage}/candidates")
    return next(
        item
        for item in listing["items"]
        if item["currentAttemptId"] == response.json()["data"]["attemptId"]
    )


def ui_surface(workflow, fixture="surface"):
    """Run the UI surface stage over case ``C1`` and complete it; returns the run."""
    body, response = ui_launch(
        workflow, "ui_surface", sourceRepositoryId="frontend", functionCaseIds=["C1"]
    )
    assert response.status_code == 200, response.text
    return SimpleNamespace(
        body=body,
        response=response,
        candidate=ui_complete(workflow, "ui_surface", body, response, fixture),
    )


def surface_detail(workflow, candidate):
    """Raw detail response of a UI surface candidate."""
    return workflow.api.get(
        f"{workflow.ui_base}/stages/ui_surface/candidates/{candidate['candidateId']}",
        headers=workflow.headers,
    )


def frozen_source(workflow, run):
    """Frozen ``source`` input of a UI run."""

    async def load(session):
        attempt = await session.get(AiGenerationAttempt, run.response.json()["data"]["attemptId"])
        return attempt.input_snapshot_json["source"]

    return run_in_app(workflow, load)


def attempt_snapshot(workflow, result):
    """Frozen input snapshot of the attempt behind a chain run's ``result``."""

    async def load(session):
        attempt = await session.get(AiGenerationAttempt, result["attemptId"])
        return attempt.input_snapshot_json

    return run_in_app(workflow, load)


def worker_snapshot(workflow, run):
    """What the worker receives for a UI surface run."""

    async def load(session):
        attempt = await session.get(AiGenerationAttempt, run.response.json()["data"]["attemptId"])
        task = await session.scalar(
            sa.select(AiGenerateTask).where(AiGenerateTask.task_id == workflow.ui_task_id)
        )
        queue = await session.scalar(
            sa.select(WorkerTask).where(WorkerTask.task_id == run.body["requestId"])
        )
        authority = DirectWorkerAuthority(
            attempt.stage_id,
            attempt.id,
            workflow.user["userId"],
            task,
            attempt.input_snapshot_json,
            None,
        )
        return worker_payloads(authority, queue, stage_name="ui_surface", lease_seconds=30)[1]

    return run_in_app(workflow, load)


# ---- tests ----


def test_candidates_can_be_revised_in_sequence_and_derived(workflow):
    branch = trial_points(workflow)
    points = branch.points
    detail = read(
        workflow,
        f"{workflow.bases['function']}/stages/case_names/candidates/{points['candidateId']}",
    )
    url, body = points_revision(workflow, points)

    stale = workflow.api.post(
        url,
        headers=workflow.headers,
        json={**body, "expectedCandidateToken": "outdated", "requestId": str(uuid4())},
    )
    revision = workflow.api.post(url, headers=workflow.headers, json=body)
    replay = workflow.api.post(url, headers=workflow.headers, json=body)
    revised_points = complete(
        workflow, "function", "case_names", body, revision.json()["data"], points_artifact()
    )
    second_url, second_body = points_revision(workflow, revised_points, "再补充异常场景")
    second_revision = workflow.api.post(second_url, headers=workflow.headers, json=second_body)
    revised_again = complete(
        workflow,
        "function",
        "case_names",
        second_body,
        second_revision.json()["data"],
        points_artifact(),
    )
    revised_detail = read(
        workflow,
        f"{workflow.bases['function']}/stages/case_names/candidates/{revised_again['candidateId']}",
    )
    manual = workflow.api.post(
        f"{workflow.bases['function']}/stages/case_names/candidates/{revised_again['candidateId']}/derive",
        headers=workflow.headers,
        json={
            "expectedCandidateToken": revised_again["candidateToken"],
            "expectedAttemptId": revised_again["currentAttemptId"],
            "content": revised_detail["content"],
            "requestId": str(uuid4()),
        },
    )
    req, run = launch(
        workflow,
        "function",
        "detailed_cases",
        [
            source(branch.analysis, "function", "requirement_analysis"),
            source(manual.json()["data"], "function", "case_names"),
        ],
    )
    revised_cases = complete(
        workflow,
        "function",
        "detailed_cases",
        req,
        run,
        "cases:\n  - case_id: revised-case\n    title: revised\n",
        "yaml",
    )

    assert json.loads(detail["materialContent"]) == material_artifact()
    assert stale.status_code == 400 and stale.json()["data"]["reason"] == "concurrent_change"
    assert revision.status_code == 200, revision.text
    assert replay.status_code == 200 and replay.json()["data"]["replayed"]
    assert revised_points["derivedFromCandidateId"] == points["candidateId"]
    assert second_revision.status_code == 200, second_revision.text
    assert revised_again["derivedFromCandidateId"] == revised_points["candidateId"]
    assert manual.status_code == 200, manual.text
    assert revised_cases["generationMode"] == "trial"


def test_adopted_candidates_expose_their_material_and_sources(workflow):
    branch = trial_points(workflow)
    branch.cases = trial_cases(workflow, branch, branch.points)
    adopt(workflow, branch.material, "requirement_analysis", "extracting_text")
    options = source_options(workflow)
    adopt(workflow, branch.analysis, "function", "requirement_analysis")
    adopt(workflow, branch.points, "function", "case_names")
    current_points = read(workflow, f"{workflow.bases['function']}/stages/case_names/current")
    adopt(workflow, branch.cases, "function", "detailed_cases")

    leaf = read(workflow, f"{workflow.bases['function']}/stages/detailed_cases/current")

    assert options.status_code == 200, options.text
    assert options.json()["data"]["currentProfile"] is None
    assert json.loads(current_points["materialContent"]) == material_artifact()
    assert leaf["sourceAttemptId"] == branch.cases["currentAttemptId"]
    assert {
        (item["chainKind"], item["stage"], item["candidateId"], item["direct"])
        for item in leaf["basisSources"]
    } == {
        ("requirement_analysis", "extracting_text", branch.material["candidateId"], False),
        ("function", "requirement_analysis", branch.analysis["candidateId"], True),
        ("function", "case_names", branch.points["candidateId"], True),
    }


def test_complete_cases_freeze_the_adopted_history_verification(workflow):
    """ADR 0038: the adopted history verification is a direct upstream of the complete cases."""
    branch = trial_points(workflow)
    adopt(workflow, branch.material, "requirement_analysis", "extracting_text")

    relation_req, relation_run = launch(
        workflow, "requirement_analysis", "historical_requirement_relations"
    )
    history_source = json.loads(attempt_snapshot(workflow, relation_run)["source"]["sourceContent"])
    relation = complete(
        workflow,
        "requirement_analysis",
        "historical_requirement_relations",
        relation_req,
        relation_run,
        {
            "schemaVersion": "0.1",
            "artifactType": "historical_requirement_relation_analysis",
            "requirementId": workflow.rid,
            "materialSnapshotId": history_source["currentRequirement"]["materialSnapshotId"],
            "relations": [],
            "openQuestions": [],
        },
    )
    adopt(workflow, relation, "requirement_analysis", "historical_requirement_relations")

    history_req, history_run = launch(
        workflow, "requirement_analysis", "historical_test_case_verification"
    )
    history_input = json.loads(attempt_snapshot(workflow, history_run)["source"]["sourceContent"])
    history_result = {
        **verification_run_header(VERIFICATION_RUN_RESULT, history_input),
        "batches": [],
    }
    verification = complete(
        workflow,
        "requirement_analysis",
        "historical_test_case_verification",
        history_req,
        history_run,
        history_result,
    )
    adopt(workflow, verification, "requirement_analysis", "historical_test_case_verification")

    cases_req, cases_run = launch(
        workflow,
        "function",
        "detailed_cases",
        [
            source(branch.analysis, "function", "requirement_analysis"),
            source(branch.points, "function", "case_names"),
        ],
    )
    planning = attempt_snapshot(workflow, cases_run)["config"]["historyCasePlanning"]
    assert planning["verification"] == history_result
    assert json.loads(planning["input"]) == history_input

    # Planning is frozen, so the artifact names its historical findings even when none is reused.
    cases = complete(
        workflow,
        "function",
        "detailed_cases",
        cases_req,
        cases_run,
        {**yaml_module.safe_load(CASES_YAML), "historicalCaseFindings": []},
    )
    adopt(workflow, branch.analysis, "function", "requirement_analysis")
    adopt(workflow, branch.points, "function", "case_names")
    adopt(workflow, cases, "function", "detailed_cases")

    leaf = read(workflow, f"{workflow.bases['function']}/stages/detailed_cases/current")
    assert leaf["sourceAttemptId"] == cases["currentAttemptId"]
    assert {
        (item["chainKind"], item["stage"], item["candidateId"], item["direct"])
        for item in leaf["basisSources"]
    } == {
        ("requirement_analysis", "extracting_text", branch.material["candidateId"], False),
        ("function", "requirement_analysis", branch.analysis["candidateId"], True),
        ("function", "case_names", branch.points["candidateId"], True),
        (
            "requirement_analysis",
            "historical_requirement_relations",
            relation["candidateId"],
            False,
        ),
        (
            "requirement_analysis",
            "historical_test_case_verification",
            verification["candidateId"],
            True,
        ),
    }


def test_a_replaced_document_makes_revisions_of_a_candidate_stale(workflow):
    branch, _ = adopted_cases(workflow)
    url, body = points_revision(workflow, branch.points)
    replace_document(workflow, b"changed requirement")

    stale = workflow.api.post(
        url, headers=workflow.headers, json={**body, "requestId": str(uuid4())}
    )

    assert stale.status_code == 400 and stale.json()["data"]["reason"] == "source_stale"


def test_the_relation_graph_of_adopted_cases_runs_once_and_completes(workflow):
    _, token = adopted_cases(workflow)
    graph_url = workflow.bases["function"] + "/relations/current"
    graph_body = {"currentToken": token, "connectionId": "llm", "requestId": str(uuid4())}

    empty = read(workflow, graph_url, params={"currentToken": token})
    run = workflow.api.post(graph_url + "/run", headers=workflow.headers, json=graph_body)
    replay = workflow.api.post(graph_url + "/run", headers=workflow.headers, json=graph_body)

    async def complete_graph(session):
        attempt = await session.get(AiGenerationAttempt, run.json()["data"]["attemptId"])
        await StageWorkerTransitions(session).completed(
            attempt.stage_id,
            attempt.id,
            graph_body["requestId"],
            content=json.dumps(GRAPH),
            output_format="json",
            output_context=None,
        )
        await session.commit()

    run_in_app(workflow, complete_graph)
    current = read(workflow, graph_url, params={"currentToken": token})

    assert empty["status"] == "not_started"
    assert run.status_code == 200 and not run.json()["data"]["replayed"]
    assert replay.status_code == 200 and replay.json()["data"]["replayed"]
    assert current["status"] == "success"


def test_adopted_cases_import_once_and_reach_test_orders(workflow):
    branch, token = adopted_cases(workflow)
    url = workflow.bases["function"] + "/stages/detailed_cases/current"
    preview = workflow.api.post(
        url + "/import-preview", headers=workflow.headers, json={"expectedCurrentToken": token}
    )
    assert preview.status_code == 200, preview.text
    data = preview.json()["data"]
    body = {
        "expectedCurrentToken": token,
        "expectedLineageHash": data["fullLineageHash"],
        "previewToken": data["previewToken"],
        "requestId": str(uuid4()),
    }

    imported = workflow.api.post(url + "/import", headers=workflow.headers, json=body)
    history = read(
        workflow,
        f"/v1/requirements/{workflow.rid}/design/function/runs",
        params={"pipelineFilter": "imported"},
    )
    replay = workflow.api.post(url + "/import", headers=workflow.headers, json=body)
    chain = read(workflow, workflow.bases["function"])
    order = make_order(
        workflow.api, workflow.headers, requirement_sprint(workflow), name="candidate graph"
    )
    added = workflow.api.post(
        f"/v1/test-orders/{order['orderId']}/cases",
        headers=workflow.headers,
        json={"caseIds": [imported.json()["data"]["changedCaseIds"][0]]},
    )
    graph = read(workflow, f"/v1/test-orders/{order['orderId']}/graph-input")

    imported_run = next(
        item for item in history["items"] if item["runId"] == branch.cases["currentAttemptId"]
    )
    final_stage = next(item for item in chain["stages"] if item["stage"] == "detailed_cases")
    assert imported.status_code == 200 and imported.json()["data"]["imported"], imported.text
    assert imported_run["reviewStatus"] == "approved"
    assert imported_run["importStatus"] == "imported"
    assert imported_run["importedTargets"]
    assert replay.status_code == 200 and replay.json()["data"]["replayed"]
    assert chain["candidateMode"] is True
    assert final_stage["state"] == "approved"
    assert not {"versions", "latestVersion", "draft"} & final_stage.keys()
    assert imported_case_count(workflow) == 1
    assert added.status_code == 200, added.text
    assert json.loads(graph["requirements"][0]["requirement_content"]) == material_artifact()


def test_a_profile_run_leaves_an_unadopted_candidate_that_viewers_can_only_read(
    workflow, monkeypatch
):
    branch, token = adopted_cases(workflow)
    candidates = run_profile(workflow, monkeypatch)
    candidate = candidates["items"][0]
    viewer = add_viewer(workflow)
    current = read(workflow, workflow.profile_base + "/current")
    options = source_options(workflow)
    detail = read(workflow, f"{workflow.profile_base}/candidates/{candidate['candidateId']}")
    revision_url, revision_body = points_revision(workflow, branch.points)
    graph_url = workflow.bases["function"] + "/relations/current"
    refused = [
        workflow.api.post(
            revision_url,
            headers=viewer,
            json={**revision_body, "requestId": str(uuid4())},
        ).status_code,
        workflow.api.post(
            graph_url + "/run",
            headers=viewer,
            json={"currentToken": token, "connectionId": "llm", "requestId": str(uuid4())},
        ).status_code,
        workflow.api.post(
            workflow.profile_base + "/current/adopt",
            headers=viewer,
            json=profile_adoption(candidate, current["currentToken"]),
        ).status_code,
    ]
    readable = [
        workflow.api.get(graph_url, headers=viewer, params={"currentToken": token}).status_code,
        workflow.api.get(workflow.profile_base + "/candidates", headers=viewer).status_code,
    ]

    assert current["candidateId"] is None
    assert candidates["total"] == 1
    assert options.status_code == 200, options.text
    assert options.json()["data"]["currentProfile"] is None
    assert json.loads(detail["content"])["overallSummary"] == "profile"
    assert refused == [403, 403, 403]
    assert readable == [200, 200]


def test_the_adopted_profile_feeds_ui_sources_until_it_is_cleared(workflow, monkeypatch):
    adopted_cases(workflow)
    candidate = run_profile(workflow, monkeypatch)["items"][0]
    request, adoption = adopt_profile(workflow, candidate)
    patch_ui_source(monkeypatch)
    check_url = f"/v1/requirements/{workflow.rid}/generation/ui/source-check"

    again = workflow.api.post(
        workflow.profile_base + "/current/adopt", headers=workflow.headers, json=request
    )
    options = source_options(workflow)
    checked = workflow.api.post(
        check_url,
        headers=workflow.headers,
        json={
            "profileCandidateId": candidate["candidateId"],
            "repositoryId": "frontend",
            "pinnedCommit": "commit-a",
        },
    )
    blocked = workflow.api.post(
        check_url,
        headers=workflow.headers,
        json={
            "profileCandidateId": "old-profile",
            "repositoryId": "frontend",
            "pinnedCommit": "commit-a",
        },
    )
    cleared = workflow.api.post(
        workflow.profile_base + "/current/clear",
        headers=workflow.headers,
        json={"expectedCurrentToken": adoption["contentToken"], "requestId": str(uuid4())},
    )
    old_replay = workflow.api.post(
        workflow.profile_base + "/current/adopt", headers=workflow.headers, json=request
    )

    assert again.status_code == 200 and again.json()["data"]["replayed"]
    assert options.status_code == 200, options.text
    assert options.json()["data"]["currentProfile"]["candidateId"] == candidate["candidateId"]
    assert options.json()["data"]["currentProfile"]["repositories"][0]["commit"] == "commit-a"
    assert "private.example" not in options.text and "private-connection" not in options.text
    assert checked.status_code == 200 and checked.json()["data"]["changed"]
    assert blocked.status_code == 400
    assert cleared.status_code == 200, cleared.text
    assert old_replay.status_code == 200 and old_replay.json()["data"]["replayed"]
    assert read(workflow, workflow.profile_base + "/current")["candidateId"] is None


def test_ui_surface_launch_validates_its_profile_repository_and_actor(workflow, monkeypatch):
    ready = ui_ready(workflow, monkeypatch)

    _, missing_repository = ui_launch(workflow, "ui_surface", functionCaseIds=["C1"])
    _, stale_profile = ui_launch(
        workflow,
        "ui_surface",
        sourceRepositoryId="frontend",
        sourceProfileCandidateId="old-profile",
        functionCaseIds=["C1"],
    )
    unauthorized = workflow.api.post(
        f"{workflow.ui_base}/stages/ui_surface/candidate-run",
        headers=ready.viewer,
        json={
            "connectionId": "llm",
            "sourceRepositoryId": "frontend",
            "functionCaseIds": ["C1"],
        },
    )
    monkeypatch.setattr(
        UiGenerationSourceService,
        "_project",
        project_read_that(
            workflow,
            partial(
                set_slot_token,
                source_candidate_id=ready.candidate["candidateId"],
                token="changed-during-gitlab-read",
            ),
        ),
    )
    _, raced = ui_launch(
        workflow, "ui_surface", sourceRepositoryId="frontend", functionCaseIds=["C1"]
    )

    assert missing_repository.status_code == 400
    assert stale_profile.status_code == 400
    assert stale_profile.json()["data"]["reason"] == "concurrent_change"
    assert unauthorized.status_code == 403
    assert raced.status_code == 400 and raced.json()["data"]["reason"] == "concurrent_change"


def test_ui_surfaces_freeze_their_sources_replay_and_can_be_revised(workflow, monkeypatch):
    ready = ui_ready(workflow, monkeypatch)
    first, second = ui_surface(workflow), ui_surface(workflow)
    surface_a = first.candidate

    detail = surface_detail(workflow, surface_a)
    revision_body = {
        "expectedCandidateToken": surface_a["candidateToken"],
        "expectedAttemptId": surface_a["currentAttemptId"],
        "connectionId": "llm",
        "gitlabConnectionId": "ui-connection",
        "instruction": "补充错误提示",
        "requestId": str(uuid4()),
    }
    revision = workflow.api.post(
        f"{workflow.ui_base}/stages/ui_surface/candidates/{surface_a['candidateId']}/revision",
        headers=workflow.headers,
        json=revision_body,
    )
    revised_surface = ui_complete(workflow, "ui_surface", revision_body, revision, "surface")
    revised_detail = read(
        workflow,
        f"{workflow.ui_base}/stages/ui_surface/candidates/{revised_surface['candidateId']}",
    )
    frozen_a = frozen_source(workflow, first)
    frozen_b = frozen_source(workflow, second)
    replay = workflow.api.post(
        f"{workflow.ui_base}/stages/ui_surface/candidate-run",
        headers=workflow.headers,
        json=first.body,
    )
    worker_input = worker_snapshot(workflow, first)

    assert detail.status_code == 200, detail.text
    detail_source = detail.json()["data"]["sourceInputs"]
    assert detail_source["repository"]["profileCandidateId"] == ready.candidate["candidateId"]
    assert detail_source["repository"]["commit"] == "commit-a"
    assert detail_source["cases"][0]["caseId"] == "C1"
    assert "connectionId" not in detail.text and "cloneUrl" not in detail.text
    assert revision.status_code == 200, revision.text
    assert revised_surface["derivedFromCandidateId"] == surface_a["candidateId"]
    assert revised_detail["sourceInputs"]["repository"]["commit"] == "commit-a"
    assert frozen_a["uiSourceBatchId"] != frozen_b["uiSourceBatchId"]
    assert frozen_a["sourceRepository"]["commit"] == "commit-a"
    assert frozen_a["bindings"][0]["connectionId"] == "ui-connection"
    assert replay.status_code == 200 and replay.json()["data"]["replayed"]
    assert worker_input["candidateProtocol"] == "single-current/1"
    assert worker_input["run"]["uiSourceBatchId"] == frozen_a["uiSourceBatchId"]
    assert worker_input["run"]["functionalCases"][0]["caseId"] == "C1"
    assert worker_input["run"]["sourceRepository"]["commit"] == "commit-a"
    assert "candidateInput" not in worker_input["run"]


def test_ui_design_validates_its_sources(workflow, monkeypatch):
    ui_ready(workflow, monkeypatch)
    first, second = ui_surface(workflow), ui_surface(workflow)
    surface_a = first.candidate
    design = {
        "generationMode": "trial",
        "sourceSelections": [source(surface_a, "ui", "ui_surface")],
    }

    monkeypatch.setattr(
        UiGenerationSourceService,
        "_project",
        project_read_that(
            workflow,
            partial(
                set_surface_token,
                candidate_id=surface_a["candidateId"],
                token="changed-during-gitlab-read",
            ),
        ),
    )
    _, changed_source = ui_launch(workflow, "ui_design", **design)
    monkeypatch.setattr(
        UiGenerationSourceService, "_project", AsyncMock(return_value=dict(GITLAB_PROJECT))
    )
    run_in_app(
        workflow,
        partial(
            set_surface_token,
            candidate_id=surface_a["candidateId"],
            token=surface_a["candidateToken"],
        ),
    )
    run_in_app(workflow, partial(set_case_title, title="功能用例已修改"))
    _, changed_case = ui_launch(workflow, "ui_design", **design)
    run_in_app(workflow, partial(set_case_title, title="显示记录名称"))
    design_body, design_run = ui_launch(workflow, "ui_design", **design)
    design_a = ui_complete(workflow, "ui_design", design_body, design_run, "design")
    _, mixed = ui_launch(
        workflow,
        "ui_yaml",
        generationMode="trial",
        sourceSelections=[
            source(second.candidate, "ui", "ui_surface"),
            source(design_a, "ui", "ui_design"),
        ],
    )

    assert changed_source.status_code == 400
    assert changed_source.json()["data"]["reason"] == "concurrent_change"
    assert changed_case.status_code == 400
    assert changed_case.json()["data"]["reason"] == "source_stale"
    assert design_run.status_code == 200, design_run.text
    assert mixed.status_code == 400, mixed.text
    assert mixed.json()["data"]["reason"] == "source_conflict"


def test_ui_candidates_can_be_adopted_and_imported(workflow, monkeypatch):
    ui_ready(workflow, monkeypatch)
    surface = ui_surface(workflow)
    design_body, design_run = ui_launch(
        workflow,
        "ui_design",
        generationMode="trial",
        sourceSelections=[source(surface.candidate, "ui", "ui_surface")],
    )
    design_a = ui_complete(workflow, "ui_design", design_body, design_run, "design")
    detail_source = surface_detail(workflow, surface.candidate).json()["data"]["sourceInputs"]

    adopt(workflow, surface.candidate, "ui", "ui_surface")
    current = read(workflow, f"{workflow.ui_base}/stages/ui_surface/current")
    adopt(workflow, design_a, "ui", "ui_design")
    yaml_body, yaml_run = ui_launch(workflow, "ui_yaml")
    yaml_candidate = ui_complete(workflow, "ui_yaml", yaml_body, yaml_run, "draft", yaml=True)
    yaml_token = adopt(workflow, yaml_candidate, "ui", "ui_yaml")
    preview = workflow.api.post(
        f"{workflow.ui_base}/stages/ui_yaml/current/import-preview",
        headers=workflow.headers,
        json={"expectedCurrentToken": yaml_token, "targetId": "ui-target-suite"},
    )
    assert preview.status_code == 200, preview.text
    preview_data = preview.json()["data"]
    body = {
        "expectedCurrentToken": yaml_token,
        "expectedLineageHash": preview_data["fullLineageHash"],
        "previewToken": preview_data["previewToken"],
        "targetId": "ui-target-suite",
        "requestId": str(uuid4()),
    }

    imported = workflow.api.post(
        f"{workflow.ui_base}/stages/ui_yaml/current/import", headers=workflow.headers, json=body
    )
    retry = workflow.api.post(
        f"{workflow.ui_base}/stages/ui_yaml/current/import", headers=workflow.headers, json=body
    )

    assert yaml_run.status_code == 200, yaml_run.text
    assert current["sourceInputs"]["sourceBatchId"] == detail_source["sourceBatchId"]
    assert imported.status_code == 200 and imported.json()["data"]["imported"], imported.text
    assert retry.status_code == 200 and retry.json()["data"]["replayed"], retry.text


def test_ui_surface_elements_import_into_the_frozen_repository(workflow, monkeypatch):
    ready = ui_ready(workflow, monkeypatch)
    surface = ui_surface(workflow, "surface_import")
    adopt(workflow, surface.candidate, "ui", "ui_surface")
    current = read(workflow, f"{workflow.ui_base}/stages/ui_surface/current")
    url = f"{workflow.ui_base}/stages/ui_surface/current/element-library-import"
    library_url = "/v1/software-repositories/frontend-binding"

    preview = workflow.api.post(
        url,
        headers=workflow.headers,
        json={"expectedCurrentToken": current["currentToken"], "dryRun": True},
    )
    assert preview.status_code == 200, preview.text
    preview_data = preview.json()["data"]
    assert preview_data["repository"] == {
        "softwareRepositoryId": "frontend-binding",
        "name": "frontend",
    }
    assert preview_data["totals"] == {
        "total": 9,
        "create": 5,
        "existing": 0,
        "skipped": 4,
        "verified": 3,
        "pending": 2,
    }
    assert [
        (group["routeTemplate"], group["create"], group["skipped"])
        for group in preview_data["groups"]
    ] == [("/records", 3, 3), ("/orders/:id", 2, 0)]
    assert {item["reason"] for item in preview_data["skippedItems"]} == {
        "ambiguous",
        "missing",
        "parameterized",
        "no_locator",
    }
    assert read(workflow, library_url + "/ui-element-groups")["total"] == 0

    records_only = workflow.api.post(
        url,
        headers=workflow.headers,
        json={
            "expectedCurrentToken": current["currentToken"],
            "dryRun": False,
            "routeTemplates": ["/records"],
        },
    )
    assert records_only.status_code == 200, records_only.text
    assert records_only.json()["data"]["totals"] == {
        "total": 6,
        "create": 3,
        "existing": 0,
        "skipped": 3,
        "verified": 2,
        "pending": 1,
    }
    groups = read(workflow, library_url + "/ui-element-groups")["items"]
    assert [(group["routeTemplate"], group["elementCount"]) for group in groups] == [
        ("/records", 3)
    ]
    elements = read(workflow, library_url + "/ui-elements", params={"pageSize": 100})["items"]
    assert {(item["name"], item["verificationStatus"]) for item in elements} == {
        ("记录名称", "verified"),
        ("搜索记录", "pending"),
        ("保存成功", "verified"),
    }

    retry_preview = workflow.api.post(
        url,
        headers=workflow.headers,
        json={
            "expectedCurrentToken": current["currentToken"],
            "dryRun": True,
            "routeTemplates": ["/records", "/orders/:id"],
        },
    )
    assert retry_preview.status_code == 200, retry_preview.text
    assert retry_preview.json()["data"]["totals"]["existing"] == 3
    assert retry_preview.json()["data"]["totals"]["create"] == 2

    remaining = workflow.api.post(
        url,
        headers=workflow.headers,
        json={
            "expectedCurrentToken": current["currentToken"],
            "dryRun": False,
            "routeTemplates": ["/orders/:id"],
        },
    )
    assert remaining.status_code == 200, remaining.text
    assert remaining.json()["data"]["totals"] == {
        "total": 2,
        "create": 2,
        "existing": 0,
        "skipped": 0,
        "verified": 1,
        "pending": 1,
    }
    assert len(remaining.json()["data"]["createdElementIds"]) == 2
    groups = read(workflow, library_url + "/ui-element-groups")["items"]
    assert [(group["routeTemplate"], group["elementCount"]) for group in groups] == [
        ("/orders/:id", 2),
        ("/records", 3),
    ]

    stale = workflow.api.post(
        url,
        headers=workflow.headers,
        json={"expectedCurrentToken": "changed-token", "dryRun": True},
    )
    refused = workflow.api.post(
        url,
        headers=ready.viewer,
        json={"expectedCurrentToken": current["currentToken"], "dryRun": True},
    )
    empty = workflow.api.post(
        url,
        headers=workflow.headers,
        json={"expectedCurrentToken": current["currentToken"], "routeTemplates": []},
    )
    unknown = workflow.api.post(
        url,
        headers=workflow.headers,
        json={"expectedCurrentToken": current["currentToken"], "routeTemplates": ["/missing"]},
    )
    assert stale.status_code == 400
    assert stale.json()["data"]["reason"] == "concurrent_change"
    assert refused.status_code == 403
    assert empty.status_code == 400
    assert unknown.status_code == 400


def test_adoption_continuation_survives_a_concurrent_replacement(workflow, monkeypatch):
    branch, _ = adopted_cases(workflow)
    point_url = workflow.bases["function"] + "/stages/case_names"
    point_current = read(workflow, point_url + "/current")
    continue_body = {
        "action": "adopt",
        "candidateId": branch.points["candidateId"],
        "expectedCandidateToken": branch.points["candidateToken"],
        "expectedAttemptId": branch.points["currentAttemptId"],
        "expectedCurrentToken": point_current["currentToken"],
        "requestId": str(uuid4()),
        "continueAfter": True,
        "connectionId": "llm",
    }
    original_dispatch = CandidateDispatchApplication.run

    async def replace_then_dispatch(self, **kwargs):
        # Another writer replaces the token between the review and its continuation.
        await with_session(
            workflow.api.app,
            partial(
                set_slot_token,
                source_candidate_id=branch.points["candidateId"],
                token="concurrent-replacement",
            ),
        )
        return await original_dispatch(self, **kwargs)

    with monkeypatch.context() as changes:
        changes.setattr(CandidateDispatchApplication, "run", replace_then_dispatch)
        raced = workflow.api.post(
            point_url + "/adoption", headers=workflow.headers, json=continue_body
        )
    raced_replay = workflow.api.post(
        point_url + "/adoption", headers=workflow.headers, json=continue_body
    )
    raced_current = read(workflow, point_url + "/current")
    # Retrying a successful review must not start another worker.
    continue_body.update(expectedCurrentToken=raced_current["currentToken"], requestId=str(uuid4()))

    continued = workflow.api.post(
        point_url + "/adoption", headers=workflow.headers, json=continue_body
    )
    continued_again = workflow.api.post(
        point_url + "/adoption", headers=workflow.headers, json=continue_body
    )
    continuation = continued.json()["data"]

    assert raced.status_code == 200, raced.text
    assert raced.json()["data"]["continuationAttemptId"] is None
    assert "请刷新后重试" in raced.json()["data"]["continuationError"]
    assert raced_replay.status_code == 200 and raced_replay.json()["data"]["replayed"]
    assert raced_replay.json()["data"]["continuationAttemptId"] is None
    assert "请刷新后重试" in raced_replay.json()["data"]["continuationError"]
    assert raced_current["candidateId"] == branch.points["candidateId"]
    assert raced_current["currentToken"] == "concurrent-replacement"
    assert continued.status_code == 200, continued.text
    assert continuation["continuationAttemptId"] and not continuation["continuationError"]
    assert continued_again.status_code == 200, continued_again.text
    assert continued_again.json()["data"]["replayed"]
    assert (
        continued_again.json()["data"]["continuationAttemptId"]
        == continuation["continuationAttemptId"]
    )


def test_candidate_source_check_detects_commit_and_token_changes(workflow, monkeypatch):
    ui_ready(workflow, monkeypatch)
    surface = ui_surface(workflow).candidate
    url = f"{workflow.ui_base}/stages/ui_surface/candidates/{surface['candidateId']}/source-check"
    candidate_check = {"expectedCandidateToken": surface["candidateToken"]}
    _, outsider = account(workflow.api, "profile-outsider")

    checked = workflow.api.post(url, headers=workflow.headers, json=candidate_check)
    stale = workflow.api.post(
        url, headers=workflow.headers, json={"expectedCandidateToken": "old-token"}
    )
    refused = workflow.api.post(url, headers=outsider, json=candidate_check)
    monkeypatch.setattr(
        UiGenerationSourceService,
        "resolve_latest_commit",
        head_read_that(
            workflow,
            partial(
                set_surface_token,
                candidate_id=surface["candidateId"],
                token="changed-during-head-check",
            ),
        ),
    )
    raced = workflow.api.post(url, headers=workflow.headers, json=candidate_check)

    assert checked.status_code == 200, checked.text
    assert checked.json()["data"]["pinnedCommit"] == "commit-a"
    assert checked.json()["data"]["currentCommit"] == "commit-b"
    assert checked.json()["data"]["changed"] is True
    assert stale.status_code == 400 and stale.json()["data"]["reason"] == "concurrent_change"
    assert refused.status_code == 403
    assert raced.status_code == 400 and raced.json()["data"]["reason"] == "concurrent_change"


def test_ui_surface_uses_functional_cases_and_keeps_credentials_private(workflow, monkeypatch):
    from testing_agent.core.config import get_settings
    from testing_agent.services.integration_credentials import IntegrationCredentialCipher

    ui_ready(workflow, monkeypatch)

    async def seed_connection(session):
        session.add(
            IntegrationConnection(
                connection_id="ui-connection",
                user_id=workflow.user["userId"],
                project_id=workflow.pid,
                provider="gitlab",
                name="gitlab",
                status="active",
                base_url="https://gitlab.example.com",
                secret_json={"token": "test"},
            )
        )
        await session.commit()

    run_in_app(workflow, seed_connection)
    settings = get_settings()
    browser = {
        "url": "https://test-ui.example.test",
        "loginNote": "账号 test-ui-user，密码 fixture-password-marker，验证码 2468",
    }
    body, response = ui_launch(
        workflow, "ui_surface", sourceRepositoryId="frontend", uiSurfaceBrowser=browser
    )
    assert response.status_code == 200, response.text
    attempt_id = response.json()["data"]["attemptId"]
    task_id = body["requestId"]
    internal = f"/internal/ai-worker/tasks/{task_id}"
    worker_headers = {"X-Worker-Token": settings.worker_key}

    async def claimed(session):
        attempt = await session.get(AiGenerationAttempt, attempt_id)
        source = attempt.input_snapshot_json["source"]
        assert source["functionalCases"][0]["caseId"] == "C1"
        assert source["uiSurfaceMaterial"]["content"] == material_artifact()
        assert browser["loginNote"] not in json.dumps(attempt.input_snapshot_json)
        assert (
            json.loads(
                IntegrationCredentialCipher(settings.integration_key).decrypt(
                    attempt.ui_browser_credentials
                )
            )
            == browser
        )
        task = await session.scalar(sa.select(WorkerTask).where(WorkerTask.task_id == task_id))
        task.status = attempt.status = "running"
        task.worker_id = "probe"
        task.lease_expires_at = datetime.now(UTC) + timedelta(minutes=1)
        await session.commit()
        return source["uiSurfaceMaterial"]["candidateId"]

    material_id = run_in_app(workflow, claimed)
    snapshot = workflow.api.get(internal + "/snapshot", headers=worker_headers)
    assert snapshot.status_code == 200, snapshot.text
    snapshot_json = snapshot.json()
    assert snapshot_json["currentStage"] == "ui_surface"
    assert snapshot_json["run"]["uiWorkflowVersion"] == "ui_three_stage/1.0"
    assert snapshot_json["run"]["uiSurfaceMaterial"]["candidateId"]
    assert snapshot_json["run"]["functionalCases"][0]["caseId"] == "C1"
    assert snapshot_json["run"]["uiSurfaceBrowserUrl"] == internal + "/ui-surface-browser"
    assert workflow.api.get(internal + "/ui-surface-browser").status_code in {401, 403}
    ready = workflow.api.get(internal + "/ui-surface-browser", headers=worker_headers)
    assert ready.status_code == 200, ready.text
    assert ready.json() == browser and ready.headers["Cache-Control"] == "no-store"
    artifact = {
        "schemaVersion": "ui_test_surface/1.0",
        "materialCandidateId": material_id,
        "app": {"framework": "react", "entryRoute": "/projects", "loginRoute": "/login"},
        "pages": [
            {
                "pageId": "page-projects",
                "route": "/projects",
                "componentFile": "src/Projects.tsx",
                "title": "项目列表",
                "sourceRef": "src/Projects.tsx:10",
            }
        ],
        "containers": [],
        "controls": [
            {
                "controlId": "create-project",
                "pageId": "page-projects",
                "containerId": "",
                "sourceRef": "src/Projects.tsx:20",
                "controlType": "button",
                "semanticName": "新建项目",
                "visibleText": "新建项目",
                "role": "button",
                "uniqueness": "unknown",
                "locatorCandidates": [
                    {
                        "locatorType": "css",
                        "locatorValue": 'button[data-testid="create"]',
                        "evidenceType": "source",
                        "confirmed": False,
                        "sourceRef": "src/Projects.tsx:20",
                        "reason": "源码声明的 data-testid 唯一",
                        "context": {"object": None, "state": "项目列表", "scope": "page-projects"},
                    }
                ],
                "verification": {
                    "status": "confirmed",
                    "matches": 1,
                    "tag": "button",
                    "label": "新建项目",
                    "locator": {
                        "locatorType": "css",
                        "locatorValue": 'button[data-testid="create"]',
                    },
                },
            }
        ],
        "feedback": [],
        "interactions": [],
        "unknowns": [],
        "inspectionCoverage": [
            {
                "area": "项目列表",
                "caseIds": ["C1"],
                "pageIds": ["page-projects"],
                "componentFiles": ["src/Projects.tsx"],
                "status": "inspected",
                "reason": "",
            }
        ],
        "evidenceIssues": [],
        "runtimeVerification": {
            "scopes": [
                {
                    "scopeId": "page:page-projects",
                    "pageId": "page-projects",
                    "containerId": "",
                    "route": "/projects",
                    "state": "项目列表",
                    "reached": True,
                    "reason": "",
                    "durationMs": 1200,
                    "sourceControls": 1,
                    "confirmed": 1,
                    "ambiguous": 0,
                    "missing": 0,
                    "notChecked": 0,
                    "runtimeControls": 0,
                }
            ],
            "controls": [],
            "evidence": {},
            "summary": {
                "sourceControls": 1,
                "confirmed": 1,
                "ambiguous": 0,
                "missing": 0,
                "notChecked": 0,
                "runtimeControls": 0,
            },
        },
    }
    progress = workflow.api.patch(
        internal + "/progress",
        headers=worker_headers,
        json={
            "attemptId": attempt_id,
            "workerId": "probe",
            "currentStage": "ui_surface",
            "stageStatus": "waiting_review",
            "configJson": {"uiSurface": artifact},
        },
    )
    assert progress.status_code == 204, progress.text

    async def terminal(session):
        attempt = await session.get(AiGenerationAttempt, attempt_id)
        assert attempt.status == "success"
        assert attempt.ui_browser_credentials is None
        assert json.loads(attempt.output_content) == artifact

    run_in_app(workflow, terminal)
    current = read(workflow, f"{workflow.ui_base}/stages/ui_surface/current")
    assert not current.get("candidateId")
    candidates = read(workflow, f"{workflow.ui_base}/stages/ui_surface/candidates")
    assert len(candidates["items"]) == 1
    surface_candidate = candidates["items"][0]
    assert adopt(workflow, surface_candidate, "ui", "ui_surface")
    _, design_run = ui_launch(
        workflow,
        "ui_design",
        generationMode="trial",
        sourceSelections=[source(surface_candidate, "ui", "ui_surface")],
    )
    assert design_run.status_code == 200, design_run.text


def test_ui_surface_element_import_rolls_back_when_a_later_group_fails(workflow, monkeypatch):
    ui_ready(workflow, monkeypatch)
    surface = ui_surface(workflow, "surface_import")
    adopt(workflow, surface.candidate, "ui", "ui_surface")
    current = read(workflow, f"{workflow.ui_base}/stages/ui_surface/current")
    original = UiElementService._new_group
    calls = 0

    def fail_on_second_group(self, *args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise dynamic_error(ErrBadRequest, "模拟元素库写入失败")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(UiElementService, "_new_group", fail_on_second_group)
    failed = workflow.api.post(
        f"{workflow.ui_base}/stages/ui_surface/current/element-library-import",
        headers=workflow.headers,
        json={"expectedCurrentToken": current["currentToken"], "dryRun": False},
    )

    assert failed.status_code == 400
    assert (
        read(workflow, "/v1/software-repositories/frontend-binding/ui-element-groups")["total"] == 0
    )


# ---- automatic API matching ----


@pytest.fixture
def api_match_ready(workflow, monkeypatch, request):
    from testing_agent.core.config import get_settings
    from testing_agent.domain.api_interface import path_key
    from testing_agent.models.api_interface import ApiInterface
    from testing_agent.models.requirement_software_repository import RequirementSoftwareRepository

    body, receipt = launch(workflow, "requirement_analysis", "extracting_text")
    artifact = material_artifact()
    artifact["materialBlocks"][0]["content"]["text"] = "通过 POST /orders 创建订单"
    candidate = complete(
        workflow, "requirement_analysis", "extracting_text", body, receipt, artifact
    )
    adopt(workflow, candidate, "requirement_analysis", "extracting_text")
    run_in_app(workflow, partial(seed_ui_source, workflow=workflow))

    multirepo = getattr(request, "param", None) == "multi"

    async def seed_interfaces(session):
        session.add(
            RequirementSoftwareRepository(
                requirement_id=workflow.rid,
                software_repository_id="frontend-binding",
                branch="main",
                created_by_user_id=workflow.user["userId"],
            )
        )
        session.add(
            ApiInterface(
                interface_id="orders-create",
                software_repository_id="frontend-binding",
                name="创建订单",
                method="POST",
                path="/orders",
                path_key=path_key("/orders"),
            )
        )
        if multirepo:
            session.add(
                SoftwareRepository(
                    software_repository_id="second-binding",
                    project_id=workflow.pid,
                    name="orders alternate",
                    repository_project_id="frontend",
                    repository_group_id="group",
                    repository_instance_key=instance_key("https://git.other.example"),
                    repository_instance_url="https://git.other.example",
                    repository_path="team/frontend",
                    repository_name="frontend",
                    created_by_user_id=workflow.user["userId"],
                )
            )
            await session.flush()
            session.add(
                RequirementSoftwareRepository(
                    requirement_id=workflow.rid,
                    software_repository_id="second-binding",
                    branch="main",
                    created_by_user_id=workflow.user["userId"],
                )
            )
            session.add(
                ApiInterface(
                    interface_id="orders-alt",
                    software_repository_id="second-binding",
                    name="另一仓库创建订单",
                    method="POST",
                    path="/orders",
                    path_key=path_key("/orders"),
                )
            )
        await session.commit()

    run_in_app(workflow, seed_interfaces)

    async def multirepo_snapshot(*args, **kwargs):
        value = await profile_snapshot(*args, **kwargs)
        value["bindings"].append(
            {
                **value["bindings"][0],
                "bindingId": "second-binding",
                "softwareRepositoryId": "second-binding",
                "instanceUrl": "https://git.other.example",
            }
        )
        return value

    profile = run_profile(
        workflow, monkeypatch, snapshot=multirepo_snapshot if multirepo else profile_snapshot
    )["items"][0]
    adopt_profile(workflow, profile)

    async def retire_fixture_workers(session):
        await session.execute(sa.update(WorkerTask).values(status="success"))
        await session.commit()

    run_in_app(workflow, retire_fixture_workers)
    workflow.match_url = f"/v1/requirements/{workflow.rid}/generation/api/interface-match"
    workflow.worker_headers = {"X-Worker-Token": get_settings().worker_key}
    workflow.bases["api"] = f"/v1/requirements/{workflow.rid}/generation/api"
    return workflow


def browser_post(workflow, path, *, status=202, **body):
    response = workflow.api.post(
        workflow.match_url + path,
        headers=workflow.headers,
        json={"requestId": str(uuid4()), "connectionId": "llm", **body},
    )
    assert response.status_code == status, response.text
    return response.json()["data"]


def match_worker_claim(workflow, capabilities=(), *, status=200):
    response = workflow.api.post(
        "/internal/ai-worker/tasks/claim",
        headers=workflow.worker_headers,
        json={"workerId": "match-fixture", "capabilities": list(capabilities)},
    )
    assert response.status_code == status, response.text
    return response.json() if status == 200 else None


def worker_event(workflow, claim, path, *, patch=False, expected_status=204, **body):
    url = f"/internal/ai-worker/tasks/{claim['taskId']}/{path}"
    call = workflow.api.patch if patch else workflow.api.post
    response = call(
        url,
        headers=workflow.worker_headers,
        json={
            "workerId": "match-fixture",
            "taskId": claim["taskId"],
            "attemptId": claim["attemptId"],
            **body,
        },
    )
    assert response.status_code == expected_status, response.text
    return response


def simulated_match(ready, *, interface_id="orders-create", fit="direct", request_id=None):
    run = browser_post(ready, "/runs", **({"requestId": request_id} if request_id else {}))
    match_worker_claim(ready, status=204)
    claim = match_worker_claim(ready, ["api_interface_match/1.0"])
    assert claim["attemptId"] == run["attemptId"]
    assert claim["currentStage"] == "match"
    response = ready.api.get(
        f"/internal/ai-worker/tasks/{claim['taskId']}/snapshot",
        headers=ready.worker_headers,
    )
    assert response.status_code == 200, response.text
    snapshot = response.json()["run"]["apiMatchInput"]
    output = {
        "schemaVersion": "api_interface_match_result/1.0",
        "skillRevision": "fixture-v1",
        "evidence": [{"evidenceId": "ev", "sourceBlockId": "B1", "quote": "POST /orders"}],
        "scenarios": [
            {
                "scenarioId": "order",
                "title": "订单",
                "sourceBlockIds": ["B1"],
                "actions": [
                    {
                        "actionId": "create",
                        "order": 1,
                        "verb": "创建",
                        "object": "订单",
                        "required": True,
                        "sourceBlockIds": ["B1"],
                        "references": [
                            {
                                "kind": "method_path",
                                "method": "POST",
                                "path": "/orders",
                                "evidenceId": "ev",
                            }
                        ],
                    }
                ],
            }
        ],
        "actionMatches": [
            {
                "actionId": "create",
                "assessments": [
                    {
                        "candidateRef": {"interfaceId": interface_id, "recordVersion": 1},
                        "fit": fit,
                        "evidenceIds": ["ev"],
                    }
                ],
            }
        ],
    }
    worker_event(ready, claim, "started")
    for _ in range(2):
        worker_event(
            ready,
            claim,
            "completed",
            **{
                "status": "success",
                "configJson": {"apiInterfaceMatch": output},
            },
        )
    return read(ready, ready.match_url + f"/runs/{run['runId']}")["run"], snapshot


def confirmation_request(run, **overrides):
    return {
        "requestId": str(uuid4()),
        "connectionId": "llm",
        "candidateId": run["candidateId"],
        "expectedDraftRevision": run["draftRevision"],
        "scenarioIds": ["order"],
        "acknowledgeExcludedScenarioIds": [],
        **overrides,
    }


@pytest.mark.parametrize("api", ["sqlite", "mysql"], indirect=True)
def test_match_queue_confirm_replay_and_extract(api_match_ready):
    ready = api_match_ready
    request_id = str(uuid4())
    run, snapshot = simulated_match(ready, request_id=request_id)
    assert snapshot["schemaVersion"] == "api_interface_match_input/1.0"
    assert run["eligibleScenarioIds"] == ["order"]
    assert run["selections"]["create"]["origin"] == "preselected"
    replay = browser_post(ready, "/runs", requestId=request_id)
    assert replay["replayed"] and replay["runId"] == run["runId"]
    match_worker_claim(ready, ["api_match_context/1.0"], status=204)
    body = confirmation_request(run)
    confirmed = browser_post(ready, f"/runs/{run['runId']}/confirm", **body)
    replayed = browser_post(ready, f"/runs/{run['runId']}/confirm", **body)
    assert replayed == {**confirmed, "replayed": True}
    match_worker_claim(ready, status=204)
    claim = match_worker_claim(ready, ["api_match_context/1.0"])
    assert claim["attemptId"] == confirmed["extractionAttemptId"]
    response = ready.api.get(
        f"/internal/ai-worker/tasks/{claim['taskId']}/snapshot",
        headers=ready.worker_headers,
    )
    assert response.status_code == 200, response.text
    source = response.json()["run"]
    context = source["apiMatchContext"]
    key = source["interfaces"][0]["interfaceKey"]
    assert context["confirmationId"] == confirmed["confirmationId"]
    assert context["interfaces"][key]["actionIds"] == ["create"]
    worker_event(ready, claim, "started")
    invalid = {
        "currentStage": "interface_extract",
        "stageStatus": "waiting_review",
        "configJson": {"apiExtraction": {key: {"method": "POST", "path": "/unrelated"}}},
    }
    worker_event(ready, claim, "progress", patch=True, expected_status=400, **invalid)
    worker_event(
        ready,
        claim,
        "progress",
        patch=True,
        currentStage="interface_extract",
        stageStatus="waiting_review",
        configJson={"apiExtraction": {key: {"method": "POST", "path": "/orders"}}},
    )
    listing = read(ready, ready.bases["api"] + "/stages/interface_extract/candidates")
    adopt(ready, listing["items"][0], "api", "interface_extract")

    # A later manual selection on the shared chain must not change the confirmed source.
    async def seed_manual(session):
        from testing_agent.domain.api_interface import path_key
        from testing_agent.models.api_interface import ApiInterface

        session.add(
            ApiInterface(
                interface_id="manual-only",
                software_repository_id="frontend-binding",
                name="手工选择",
                method="GET",
                path="/manual",
                path_key=path_key("/manual"),
            )
        )
        await session.commit()

    run_in_app(ready, seed_manual)
    manual = ready.api.post(
        f"/v1/requirements/{ready.rid}/design/api/configuration",
        headers=ready.headers,
        json={"interfaceIds": ["manual-only"]},
    )
    assert manual.status_code == 200, manual.text
    _, design = launch(ready, "api", "api_design")
    design_claim = match_worker_claim(ready, ["api_match_context/1.0"])
    assert design_claim["attemptId"] == design["attemptId"]
    worker_event(ready, design_claim, "started")
    design_value = {
        "schemaVersion": "api_test_design/1.0",
        "interfaces": {
            key: {
                "method": "POST",
                "path": "/orders",
                "cases": [
                    {
                        "id": "create-design",
                        "title": "创建",
                        "intent": "独立创建订单",
                        "basis": {},
                        "expected": {"statusClass": "2xx"},
                    }
                ],
            }
        },
    }
    coverage = {
        "schemaVersion": "api_match_design_coverage/1.0",
        "cases": [{"designCaseId": "create-design", "actionIds": ["create"], "constraintIds": []}],
    }
    worker_event(
        ready,
        design_claim,
        "progress",
        patch=True,
        currentStage="api_design",
        stageStatus="waiting_review",
        configJson={
            "apiDesign": design_value,
            "apiExtraction": {key: {"method": "POST", "path": "/orders"}},
        },
        resultSummaryJson={"apiMatchDesignCoverage": coverage},
    )
    listing = read(ready, ready.bases["api"] + "/stages/api_design/candidates")
    adopt(ready, listing["items"][0], "api", "api_design")
    _, generated = launch(ready, "api", "generate")
    generator_claim = match_worker_claim(ready, ["api_match_context/1.0"])
    assert generator_claim["attemptId"] == generated["attemptId"]
    worker_event(ready, generator_claim, "started")
    yaml_cases = yaml_module.safe_dump(
        {
            "cases": [
                {
                    "name": "创建",
                    "description": "独立创建订单",
                    "orderNo": 1,
                    "method": "POST",
                    "urlTemplate": "/orders",
                    "bodyType": "none",
                }
            ]
        },
        allow_unicode=True,
    )
    sidecar = {
        "schemaVersion": "api_match_case_sources/1.0",
        "cases": [
            {
                **coverage["cases"][0],
                "caseOrderNo": 1,
                "interfaceKey": key,
                "interfaceId": "orders-create",
                "recordVersion": 1,
            }
        ],
    }
    worker_event(
        ready,
        generator_claim,
        "completed",
        status="success",
        resultYaml=yaml_cases,
        configJson={
            "apiDesign": design_value,
            "apiExtraction": {key: {"method": "POST", "path": "/orders"}},
        },
        resultSummaryJson={"apiMatchCaseSources": sidecar},
    )
    listing = read(ready, ready.bases["api"] + "/stages/generate/candidates")
    token = adopt(ready, listing["items"][0], "api", "generate")
    collection = ready.api.post(
        f"/v1/requirements/{ready.rid}/api-collections",
        headers=ready.headers,
        json={"name": "match result"},
    )
    assert collection.status_code == 200, collection.text
    target = collection.json()["data"]["collectionId"]
    url = ready.bases["api"] + "/stages/generate/current"
    preview = ready.api.post(
        url + "/import-preview",
        headers=ready.headers,
        json={"expectedCurrentToken": token, "targetId": target},
    )
    assert preview.status_code == 200, preview.text
    result = preview.json()["data"]
    assert result["apiMatchCaseSources"]["cases"][0]["actionIds"] == ["create"]
    imported = ready.api.post(
        url + "/import",
        headers=ready.headers,
        json={
            "requestId": str(uuid4()),
            "expectedCurrentToken": token,
            "targetId": target,
            "expectedLineageHash": result["fullLineageHash"],
            "previewToken": result["previewToken"],
        },
    )
    assert imported.status_code == 200, imported.text
    case_id = imported.json()["data"]["changedCaseIds"][0]

    async def evidence(session):
        from testing_agent.models.ai_generate_import import AiGenerateImport

        row = await session.scalar(
            sa.select(AiGenerateImport).where(AiGenerateImport.target_id == target)
        )
        return row.source_snapshot_json

    record = run_in_app(ready, evidence)
    assert record["apiMatchContext"]["confirmationId"] == confirmed["confirmationId"]
    assert record["apiMatchCaseSources"][case_id]["designCaseId"] == "create-design"
    _, manual_attempt = launch(ready, "api", "interface_extract")
    manual_claim = match_worker_claim(ready)
    assert manual_claim["attemptId"] == manual_attempt["attemptId"]
    manual_snapshot = ready.api.get(
        f"/internal/ai-worker/tasks/{manual_claim['taskId']}/snapshot", headers=ready.worker_headers
    )
    assert manual_snapshot.status_code == 200, manual_snapshot.text
    manual_source = manual_snapshot.json()["run"]
    assert "apiMatchContext" not in manual_source
    assert [item["interfaceId"] for item in manual_source["interfaces"]] == ["manual-only"]


def test_match_rejects_out_of_catalog_and_semantic_preselection(api_match_ready):
    ready = api_match_ready
    failed, _ = simulated_match(ready, interface_id="foreign-interface")
    assert failed["status"] == "failed" and "candidateId" not in failed
    run, _ = simulated_match(ready, fit="semantic")
    assert run["status"] == "awaiting_confirmation"
    assert run["eligibleScenarioIds"] == []
    assert (
        browser_post(
            ready, f"/runs/{run['runId']}/confirm", status=400, **confirmation_request(run)
        )["reason"]
        == "invalid_scenario_scope"
    )


@pytest.mark.parametrize("api", ["sqlite", "mysql"], indirect=True)
def test_confirm_detects_changed_interface_and_rolls_back_dispatch(api_match_ready, monkeypatch):
    from testing_agent.models.api_interface import ApiInterface
    from testing_agent.services import api_interface_match

    ready = api_match_ready
    run, _ = simulated_match(ready)
    original = api_interface_match.dispatch_candidate_stage

    async def fail_after_dispatch(*args, **kwargs):
        await original(*args, **kwargs)
        raise dynamic_error(ErrBadRequest, "simulated queue failure")

    body = confirmation_request(run)
    path = f"/runs/{run['runId']}/confirm"
    with monkeypatch.context() as patch:
        patch.setattr(api_interface_match, "dispatch_candidate_stage", fail_after_dispatch)
        assert browser_post(ready, path, status=409, **body)["reason"] == "stage_active"
    match_worker_claim(ready, ["api_match_context/1.0"], status=204)
    pending = read(ready, ready.match_url + f"/runs/{run['runId']}")["run"]
    assert pending["status"] == "awaiting_confirmation"

    async def edit_interface(session):
        await session.execute(sa.update(ApiInterface).values(version=2))
        await session.commit()

    run_in_app(ready, edit_interface)
    assert browser_post(ready, path, status=409, **body)["reason"] == "interface_version_changed"
    match_worker_claim(ready, ["api_match_context/1.0"], status=204)


@pytest.mark.parametrize("api", ["mysql"], indirect=True)
def test_match_mysql_concurrent_confirmations(api_match_ready):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    ready = api_match_ready
    run, _ = simulated_match(ready)
    barrier = Barrier(2)
    path = ready.match_url + f"/runs/{run['runId']}/confirm"
    body = confirmation_request(run)

    def submit(payload):
        barrier.wait(timeout=10)
        return ready.api.post(path, headers=ready.headers, json=payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(submit, body)
        second = pool.submit(submit, confirmation_request(run))
        replies = [first.result(timeout=20), second.result(timeout=20)]
    assert sorted(reply.status_code for reply in replies) == [202, 409], [r.text for r in replies]
    winner = next(reply.json()["data"] for reply in replies if reply.status_code == 202)
    claim = match_worker_claim(ready, ["api_match_context/1.0"])
    assert claim["attemptId"] == winner["extractionAttemptId"]
    match_worker_claim(ready, ["api_match_context/1.0"], status=204)


@pytest.mark.parametrize("api_match_ready", ["multi"], indirect=True)
def test_match_conflicting_repositories_and_partial_query_review(api_match_ready, monkeypatch):
    from sqlalchemy.exc import ProgrammingError

    from testing_agent.repositories import api_interface_match

    ready = api_match_ready
    run, frozen = simulated_match(ready)
    assert {item["interfaceId"] for item in frozen["catalog"]} == {"orders-create", "orders-alt"}
    assert run["selections"] == {}
    original = api_interface_match.read_repository_page

    async def one_repository_fails(session, repository_id, after, remaining):
        if repository_id == "second-binding":
            raise ProgrammingError("mock SQL", (), RuntimeError("simulated partial failure"))
        return await original(session, repository_id, after, remaining)

    monkeypatch.setattr(api_interface_match, "read_repository_page", one_repository_fails)
    partial_run, _ = simulated_match(ready)
    assert partial_run["actionMatches"][0]["matchStatus"] == "search_incomplete"
    assert {item["status"] for item in partial_run["repositories"]} == {"complete", "failed"}
    summary = partial_run["catalog"][0]
    path = ready.match_url + f"/runs/{partial_run['runId']}/selection"
    selection = {
        "requestId": str(uuid4()),
        "expectedDraftRevision": 0,
        "changes": [
            {
                "actionId": "create",
                "selection": {
                    **{
                        name: summary[name]
                        for name in ("interfaceId", "recordVersion", "definitionDigest")
                    },
                    "origin": "candidate",
                },
            }
        ],
    }
    first = ready.api.patch(path, headers=ready.headers, json=selection)
    assert first.status_code == 200, first.text
    assert first.json()["data"]["eligibleScenarioIds"] == []
    assert (
        browser_post(
            ready,
            f"/runs/{partial_run['runId']}/confirm",
            status=400,
            **confirmation_request(partial_run, expectedDraftRevision=1),
        )["reason"]
        == "invalid_scenario_scope"
    )
    reviewed = ready.api.patch(
        path,
        headers=ready.headers,
        json={
            "requestId": str(uuid4()),
            "expectedDraftRevision": 1,
            "changes": [],
            "repositoryReviews": [
                {
                    "scenarioId": "order",
                    "acknowledged": True,
                    "coverageToken": partial_run["coverageToken"],
                }
            ],
        },
    )
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["data"]["eligibleScenarioIds"] == ["order"]
    confirmed = browser_post(
        ready,
        f"/runs/{partial_run['runId']}/confirm",
        **confirmation_request(partial_run, expectedDraftRevision=2),
    )
    assert confirmed["status"] == "extract_queued"


def test_match_browser_permissions_and_cross_project_selection(api_match_ready):
    from testing_agent.domain.api_interface import path_key
    from testing_agent.models.api_interface import ApiInterface

    ready = api_match_ready
    _, developer = account(ready.api, "match-developer")
    response = ready.api.post(
        f"/v1/projects/{ready.pid}/members",
        headers=ready.headers,
        json={"name": "match-developer", "role": "developer"},
    )
    assert response.status_code == 200, response.text
    denied = ready.api.get(ready.match_url + "/runs/latest", headers=developer)
    assert denied.status_code == 403, denied.text
    pid = project(ready.api, ready.headers, "match other project")

    async def seed(session):
        session.add(
            SoftwareRepository(
                software_repository_id="foreign",
                project_id=pid,
                name="foreign",
                created_by_user_id=ready.user["userId"],
            )
        )
        await session.flush()
        session.add(
            ApiInterface(
                interface_id="foreign",
                software_repository_id="foreign",
                name="foreign",
                method="POST",
                path="/orders",
                path_key=path_key("/orders"),
            )
        )
        await session.commit()

    run_in_app(ready, seed)
    run, frozen = simulated_match(ready)
    assert [row["interfaceId"] for row in frozen["catalog"]] == ["orders-create"]
    response = ready.api.patch(
        ready.match_url + f"/runs/{run['runId']}/selection",
        headers=ready.headers,
        json={
            "requestId": str(uuid4()),
            "expectedDraftRevision": 0,
            "changes": [
                {
                    "actionId": "create",
                    "selection": {
                        "interfaceId": "foreign",
                        "recordVersion": 1,
                        "definitionDigest": "fake",
                        "origin": "manual_supplement",
                    },
                }
            ],
        },
    )
    assert response.status_code == 409, response.text
    assert "foreign" not in response.text


def test_match_retry_extract_and_stop_stale_queue(api_match_ready):
    from testing_agent.models.api_interface import ApiInterface

    ready = api_match_ready
    run, _ = simulated_match(ready)
    confirmed = browser_post(ready, f"/runs/{run['runId']}/confirm", **confirmation_request(run))
    claim = match_worker_claim(ready, ["api_match_context/1.0"])
    worker_event(ready, claim, "started")
    worker_event(
        ready, claim, "completed", status="failed", errorMessage="isolated generation failure"
    )
    path = f"/confirmations/{confirmed['confirmationId']}/retry-extraction"
    body = {"requestId": str(uuid4()), "failedAttemptId": claim["attemptId"]}
    retry = browser_post(ready, path, **body)
    assert retry["extractionAttemptId"] != claim["attemptId"]
    assert browser_post(ready, path, **body) == {**retry, "replayed": True}

    async def edit_interface(session):
        await session.execute(sa.update(ApiInterface).values(version=2))
        await session.commit()

    run_in_app(ready, edit_interface)
    match_worker_claim(ready, ["api_match_context/1.0"], status=204)
    latest = read(ready, ready.match_url + "/runs/latest")["run"]
    assert latest["freshness"] == "needs_review"
    assert latest["confirmation"]["confirmationId"] == retry["confirmationId"]


def test_match_empty_catalog_and_query_failure_are_distinct(api_match_ready, monkeypatch):
    from sqlalchemy.exc import ProgrammingError

    from testing_agent.models.api_interface import ApiInterface
    from testing_agent.repositories import api_interface_match

    ready = api_match_ready

    async def empty_catalog(session):
        await session.execute(sa.delete(ApiInterface))
        await session.commit()

    run_in_app(ready, empty_catalog)
    run = browser_post(ready, "/runs")
    claim = match_worker_claim(ready, ["api_interface_match/1.0"])
    worker_event(ready, claim, "started")
    worker_event(
        ready,
        claim,
        "completed",
        status="success",
        configJson={
            "apiInterfaceMatch": {
                "schemaVersion": "api_interface_match_result/1.0",
                "skillRevision": "fixture-v1",
                "evidence": [],
                "scenarios": [],
                "actionMatches": [],
            }
        },
    )
    current = read(ready, ready.match_url + f"/runs/{run['runId']}")["run"]
    assert current["repositories"][0]["status"] == "empty"
    assert current["eligibleScenarioIds"] == []
    rejected = ready.api.post(
        ready.match_url + f"/runs/{run['runId']}/confirm",
        headers=ready.headers,
        json=confirmation_request(current, scenarioIds=[]),
    )
    assert rejected.status_code == 400, rejected.text

    async def fail_query(*args):
        raise ProgrammingError("mock SQL", (), RuntimeError("simulated catalog failure"))

    monkeypatch.setattr(api_interface_match, "read_repository_page", fail_query)
    failed = browser_post(ready, "/runs")
    assert failed["status"] == "failed"
    match_worker_claim(ready, ["api_interface_match/1.0"], status=204)
    current = read(ready, ready.match_url + f"/runs/{failed['runId']}")["run"]
    assert current["failureReason"] == "repo_query_failed"


@pytest.mark.parametrize("api", ["mysql"], indirect=True)
def test_match_mysql_confirm_waits_for_definition_update(api_match_ready, request, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from testing_agent.models.api_interface import ApiInterface
    from testing_agent.services import api_interface_match

    ready = api_match_ready
    run, _ = simulated_match(ready)
    entered_version_check = Event()
    original = api_interface_match.lock_selected_interfaces

    async def reached_version_check(*args, **kwargs):
        entered_version_check.set()
        return await original(*args, **kwargs)

    monkeypatch.setattr(api_interface_match, "lock_selected_interfaces", reached_version_check)
    path = ready.match_url + f"/runs/{run['runId']}/confirm"
    with ThreadPoolExecutor() as pool:
        with request.getfixturevalue("mysql").begin() as connection:
            connection.execute(
                sa.update(ApiInterface)
                .where(ApiInterface.interface_id == "orders-create")
                .values(version=2)
            )
            confirmation = pool.submit(
                ready.api.post, path, headers=ready.headers, json=confirmation_request(run)
            )
            assert entered_version_check.wait(timeout=10)
            assert not confirmation.done()
        result = confirmation.result(timeout=15)
    assert result.status_code == 409, result.text
    assert result.json()["data"]["reason"] == "interface_version_changed"
    match_worker_claim(ready, ["api_match_context/1.0"], status=204)
