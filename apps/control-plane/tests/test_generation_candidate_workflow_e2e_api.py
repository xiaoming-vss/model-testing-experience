"""HTTP workflow from trial candidates to adoption and formal import."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from hashlib import sha256
from threading import Barrier, Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
import sqlalchemy as sa
import yaml as yaml_module
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError
from support.interface_config_v1 import BaselineInterfaceConfigSelection
from support.memory_storage import Storage
from support.mysql_initialization import mysql  # noqa: F401
from support.order_api import make_order
from support.project_api import account, project, project_api_session, requirement
from support.requirement_versions import (
    detailed_cases,
    material_artifact,
    points_artifact,
    scope_artifact,
)
from support.ui_generation_fixtures import FIXTURES as UI_FIXTURES
from support.ui_generation_fixtures import read as ui_fixture

from testing_agent.api.deps_common import get_file_service
from testing_agent.core.errors import ErrBadRequest, dynamic_error
from testing_agent.domain.api_interface import path_key
from testing_agent.domain.historical_test_case_artifacts import (
    VERIFICATION_RUN_RESULT,
    verification_run_header,
)
from testing_agent.models.ai_generate_import import AiGenerateImport
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.ai_generation_stage import AiGenerationStage
from testing_agent.models.api_collection import ApiCollection
from testing_agent.models.api_interface import ApiInterface
from testing_agent.models.function_test_case import FunctionTestCase
from testing_agent.models.function_test_suite import FunctionTestSuite
from testing_agent.models.generation_candidates import (
    AiGenerationCandidate,
    AiGenerationReviewReceipt,
    AiGenerationStageContent,
)
from testing_agent.models.integration_connection import IntegrationConnection
from testing_agent.models.requirement import Requirement
from testing_agent.models.software_repository import SoftwareRepository
from testing_agent.models.stored_file import StoredFile
from testing_agent.models.ui_test_suite import UiTestSuite
from testing_agent.models.worker_task import WorkerTask
from testing_agent.services import (
    api_interface_config,
    api_interface_config_match,
    api_interface_config_source,
    api_interface_config_state,
    api_interface_match_gate,
    api_scenario_collection,
    generation_candidate_adoption,
    generation_source_resolution,
)
from testing_agent.services.api_interface_match import ApiInterfaceMatch
from testing_agent.services.generation_application_scope import GenerationApplicationScope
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
CASES_YAML = detailed_cases()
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


def read(workflow, url, *, headers=None, **kwargs):
    """Return the data of an authorized GET."""
    response = workflow.api.get(url, headers=headers or workflow.headers, **kwargs)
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


def trial_points(workflow, artifact=None):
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
    points = complete(workflow, "function", "case_names", req, run, artifact or points_artifact())
    return SimpleNamespace(material=material, analysis=analysis, points=points)


def trial_cases(workflow, branch, points, output=CASES_YAML):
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
    return complete(workflow, "function", "detailed_cases", req, run, output, "yaml")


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


def imported_case_count(workflow, title="example"):
    async def count(session):
        return await session.scalar(
            sa.select(sa.func.count())
            .select_from(FunctionTestCase)
            .where(FunctionTestCase.title == title)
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
        detailed_cases("revised-case"),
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
        "schemaVersion": "0.3",
        "drafts": [],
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


def complete_relation_graph(workflow, token):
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

    return empty, run, replay, current


def test_the_relation_graph_of_adopted_cases_runs_once_and_completes(workflow):
    _, token = adopted_cases(workflow)
    empty, run, replay, current = complete_relation_graph(workflow, token)
    assert empty["status"] == "not_started"
    assert run.status_code == 200 and not run.json()["data"]["replayed"]
    assert replay.status_code == 200 and replay.json()["data"]["replayed"]
    assert current["status"] == "success"


def test_edited_cases_keep_frozen_graph_and_import_after_point_switch(workflow):
    """Read the very same adopted leaf through the graph, preview and disposition APIs."""
    from testing_agent.repositories.generation_candidate_storage import clear_current_if_unchanged

    points = points_artifact()
    goals = [
        dict(id=f"tp-1.a{i}", check=text, materialBlockIds=["B1"])
        for i, text in enumerate(["保存成功", "关闭弹窗"], 1)
    ]
    points["testPoints"][0]["assertions"] = goals
    branch = trial_points(workflow, points)
    request, run = launch(
        workflow,
        "function",
        "detailed_cases",
        [
            source(branch.analysis, "function", "requirement_analysis"),
            source(branch.points, "function", "case_names"),
        ],
    )
    cases = [
        dict(
            case_id=key,
            case_title=goal["check"],
            case_module="保存",
            test_steps=["提交"],
            expected_results=[goal["check"]],
            stepIds=["save"],
            sourcePoints=[dict(stage="case_names", pointId="tp-1")],
        )
        for key, goal in zip(("C1", "C2"), goals, strict=True)
    ]
    rows = [
        dict(
            assertionId=goal["id"],
            pointId="tp-1",
            check=goal["check"],
            materialBlockIds=["B1"],
            status="mapped",
            evidence=[
                dict(
                    caseId=case["case_id"],
                    step=1,
                    stepId="save",
                    action="提交",
                    expected=goal["check"],
                )
            ],
        )
        for case, goal in zip(cases, goals, strict=True)
    ]
    doc = dict(cases=cases, assertionEvidence=rows, historicalCaseFindings=[])
    leaf = complete(workflow, "function", "detailed_cases", request, run, json.dumps(doc), "yaml")
    base = workflow.bases["function"]
    leaf_url = base + "/stages/detailed_cases"
    candidate_url = leaf_url + "/candidates/" + leaf["candidateId"]

    def save(candidate):
        response = workflow.api.put(
            candidate_url,
            headers=workflow.headers,
            json=dict(
                expectedCandidateToken=candidate["candidateToken"],
                expectedAttemptId=candidate["currentAttemptId"],
                content=json.dumps(doc),
            ),
        )
        assert response.status_code == 200, response.text
        return response.json()["data"]

    cases.pop()
    cases[0].update(
        test_steps=["打开页面", "提交"],
        expected_results=["已打开", "保存成功"],
        stepIds=["open", "save"],
    )
    first = save(leaf)
    doc = json.loads(first["content"])
    mapped, excluded = doc["assertionEvidence"]
    assert mapped["status"] == "mapped" and mapped["evidence"][0]["step"] == 2
    assert excluded["status"] == "excluded" and "C2" in excluded["exclusionReason"]
    doc["cases"][0].update(test_steps=["确认"], expected_results=["保存成功"], stepIds=["confirm"])
    second = save(first)
    doc = json.loads(second["content"])
    mapped = doc["assertionEvidence"][0]
    assert mapped["status"] == "needs_review" and not mapped["evidence"]
    mapped.pop("reviewReason")
    mapped.update(
        status="mapped",
        evidence=[dict(rows[0]["evidence"][0], rebind=True, action="确认", stepId="confirm")],
    )
    branch.cases = save(second)
    persisted = json.loads(read(workflow, candidate_url)["content"])
    link = persisted["assertionEvidence"][0]["evidence"][0]
    assert link["stepId"] == "confirm" and "rebind" not in link
    token = adopt_branch(workflow, branch)
    before = read(workflow, leaf_url + "/current")
    assert not before["upstreamDrift"] and not before["invalidatedAt"]
    graph_url = base + "/relations/current"
    _, _, _, completed = complete_relation_graph(workflow, token)

    def read_outputs():
        graph = read(workflow, graph_url, params={"currentToken": token})
        assert (
            graph == completed and graph["status"] == "success" and graph["caseRelations"] == GRAPH
        )
        assert graph["candidateId"] == leaf["candidateId"]
        assert json.loads(graph["resultYaml"]) == persisted
        response = workflow.api.post(
            leaf_url + "/current/import-preview",
            headers=workflow.headers,
            json={"expectedCurrentToken": token},
        )
        assert response.status_code == 200, response.text
        return graph["snapshotId"], response.json()["data"]["fullLineageHash"]

    frozen = read_outputs()
    request, run = launch(workflow, "function", "case_names")
    replacement = points_artifact()
    replacement["testPoints"][0]["title"] = "【保存】验证更新结果"
    v2 = complete(workflow, "function", "case_names", request, run, replacement)
    new_token = adopt(workflow, v2, "function", "case_names")

    async def clear(session, candidate, expected):
        row = await session.get(AiGenerationCandidate, candidate["candidateId"])
        assert await clear_current_if_unchanged(
            session, stage_id=row.stage_id, expected_content_token=expected
        )
        await session.commit()

    def dispose(stage, candidate, action):
        return workflow.api.post(
            f"{base}/stages/{stage}/candidates/{candidate['candidateId']}/disposition",
            headers=workflow.headers,
            json=dict(
                action=action,
                expectedCandidateToken=candidate["candidateToken"],
                requestId=str(uuid4()),
            ),
        )

    for status in ("outdated", "cleared"):
        if status == "cleared":
            run_in_app(workflow, partial(clear, candidate=v2, expected=new_token))
        current = read(workflow, leaf_url + "/current")
        (drift,) = current.pop("upstreamDrift")
        assert (
            drift["status"] == status and drift["usedCandidateId"] == branch.points["candidateId"]
        )
        assert drift["currentCandidateId"] == (v2["candidateId"] if status == "outdated" else None)
        assert current == {k: v for k, v in before.items() if k != "upstreamDrift"}
        for action in ("reject", "delete"):
            blocked = dispose("case_names", branch.points, action)
            assert blocked.status_code == 400 and "detailed_cases" in blocked.text
        assert read_outputs() == frozen
    assert imported_case_count(workflow, "保存成功") == 0
    run_in_app(workflow, partial(clear, candidate=branch.cases, expected=token))
    assert dispose("detailed_cases", branch.cases, "delete").status_code == 200
    assert dispose("case_names", branch.points, "delete").status_code == 200


@pytest.mark.parametrize("legacy", [False, True])
def test_partial_function_import_and_remaining_cases(workflow, legacy):
    branch = trial_points(workflow)
    output = json.loads(CASES_YAML)
    output["cases"].append(dict(output["cases"][0], case_id="second", case_title="另存"))
    branch.cases = trial_cases(workflow, branch, branch.points, json.dumps(output))
    token = adopt_branch(workflow, branch)
    url = workflow.bases["function"] + "/stages/detailed_cases/current"

    def post(action, body):
        return workflow.api.post(url + "/" + action, headers=workflow.headers, json=body)

    def commit_body(selection):
        response = post("import-preview", selection)
        assert response.status_code == 200, response.text
        preview = response.json()["data"]
        return {
            **selection,
            "expectedLineageHash": preview["fullLineageHash"],
            "previewToken": preview["previewToken"],
            "requestId": str(uuid4()),
        }

    assert read(workflow, url)["importedFunctionKeys"] == []
    base = {"expectedCurrentToken": token}
    first = dict(base, selectedFunctionKeys=["new:0"])
    body = commit_body(first)
    tampered = post("import", dict(body, selectedFunctionKeys=["new:1"]))
    assert tampered.status_code == 400 and tampered.json()["data"]["reason"] == "concurrent_change"
    response = post("import", body)
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    assert result["imported"] and not result["replayed"]
    assert imported_case_count(workflow) == 1 and imported_case_count(workflow, "另存") == 0
    if legacy:

        async def restore_legacy_receipt(session):
            receipt = await session.get(AiGenerateImport, result["importRecords"][0]["importId"])
            receipt.source_snapshot_json = {
                "functionReview": {"new:0": "confirm", "new:1": "reject"}
            }
            await session.commit()

        run_in_app(workflow, restore_legacy_receipt)
    assert read(workflow, url)["importedFunctionKeys"] == ["new:0"]
    assert post("import-preview", first).status_code == 409
    remaining = dict(base, selectedFunctionKeys=["new:1"]) if legacy else base
    second = post("import", commit_body(remaining))
    assert second.status_code == 200 and second.json()["data"]["imported"], second.text
    assert read(workflow, url)["importedFunctionKeys"] == ["new:0", "new:1"]
    assert imported_case_count(workflow) == 1 and imported_case_count(workflow, "另存") == 1
    exhausted = post("import-preview", base)
    assert exhausted.status_code == 409 and "该版本全部用例已导入" in exhausted.text
    assert post("import", body).json()["data"] == {**result, "replayed": True}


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
        f"{workflow.ui_base}/stages/ui_yaml/current/import/preview",
        headers=workflow.headers,
        json={
            "expectedCurrentToken": yaml_token,
            "appendToSuiteId": "ui-target-suite",
            "selectedCaseNames": ["核对记录名称"],
        },
    )
    assert preview.status_code == 200, preview.text
    preview_data = preview.json()["data"]
    item = preview_data["uiImportItems"][0]
    assert item["softwareRepositoryId"] == "frontend-binding"
    assert item["bindings"] == [
        {
            "functionCaseId": "C1",
            "functionCaseTitle": "显示记录名称",
            "coverage": "full",
            "limitations": "",
        }
    ]
    body = {
        "expectedCurrentToken": yaml_token,
        "expectedLineageHash": preview_data["fullLineageHash"],
        "previewToken": preview_data["previewToken"],
        "appendToSuiteId": "ui-target-suite",
        "selectedCaseNames": ["核对记录名称"],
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

    result = imported.json()["data"]
    assert result["importRecords"][0]["targetType"] == "ui_case_library"
    assert result["importRecords"][0]["targetId"] == workflow.pid
    case_id = result["changedCaseIds"][0]
    detail = f"/v1/ui-test-cases/{case_id}"
    saved = read(workflow, detail)
    assert saved["functionLinks"][0]["source"] == "generated"
    assert saved["suiteRefs"][0]["suiteId"] == "ui-target-suite"
    manual = workflow.api.post(
        "/v1/function-test-suites/ui-source-suite/cases",
        headers=workflow.headers,
        json={"title": "额外覆盖"},
    )
    assert manual.status_code == 200, manual.text
    added = workflow.api.post(
        detail + "/function-links",
        headers=workflow.headers,
        json={"functionCaseId": manual.json()["data"]["caseId"], "coverage": "partial"},
    )
    assert added.status_code == 200, added.text
    endpoint = f"{workflow.ui_base}/stages/ui_yaml/current/import"
    refreshed = workflow.api.post(
        endpoint + "/preview",
        headers=workflow.headers,
        json={
            "expectedCurrentToken": yaml_token,
            "appendToSuiteId": "ui-target-suite",
            "selectedCaseNames": ["核对记录名称"],
        },
    )
    assert refreshed.status_code == 200, refreshed.text
    plan = refreshed.json()["data"]
    assert plan["requiresConfirmation"] and plan["uiImportItems"][0]["conflictCaseId"] == case_id
    overwrite = workflow.api.post(
        endpoint,
        headers=workflow.headers,
        json={
            **body,
            "previewToken": plan["previewToken"],
            "confirmOverwrite": True,
            "requestId": str(uuid4()),
        },
    )
    assert overwrite.status_code == 200, overwrite.text
    assert overwrite.json()["data"]["changedCaseIds"] == [case_id]
    updated = read(workflow, detail)
    assert updated["suiteRefs"] == saved["suiteRefs"]
    assert {link["source"] for link in updated["functionLinks"]} == {"manual", "generated"}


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
    from dataclasses import replace

    from testing_agent.core.config import ApiInterfaceMatchSettings
    from testing_agent.services import api_interface_match_gate

    match_settings = replace(
        api_interface_match_gate.get_settings(),
        api_interface_match=ApiInterfaceMatchSettings(
            enabled=True, generation_enabled=True, unified_config_enabled=True
        ),
    )
    monkeypatch.setattr(api_interface_match_gate, "get_settings", lambda: match_settings)
    monkeypatch.setattr(api_interface_config, "get_settings", lambda: match_settings)
    monkeypatch.setattr(api_interface_config_state, "get_settings", lambda: match_settings)
    from testing_agent.core.config import get_settings
    from testing_agent.domain.api_interface import path_key
    from testing_agent.models.api_interface import ApiInterface
    from testing_agent.models.requirement_software_repository import RequirementSoftwareRepository

    body, receipt = launch(workflow, "requirement_analysis", "extracting_text")
    artifact = material_artifact()
    artifact["materialBlocks"][0]["content"]["text"] = "通过 POST /orders 创建订单"
    if getattr(request, "param", None) == "state_relation":
        artifact["materialBlocks"][0]["content"]["text"] = (
            "查询采集数据的状态和 ID，仅在 READY 状态时使用 ID 启动切片"
        )
    if getattr(request, "param", None) == "scoped_gaps":
        other = deepcopy(artifact["materialBlocks"][0])
        other["id"] = "B2"
        other["content"]["text"] = "核对用户授权"
        artifact["materialBlocks"].append(other)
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


def simulated_match(
    ready,
    *,
    interface_id="orders-create",
    fit="direct",
    request_id=None,
    edit=None,
    start_path="/candidate-run",
    start_data=None,
    unified=False,
    prepare_frozen=None,
):
    params = start_data or {}
    queue_attempt = ApiInterfaceMatch.queue_attempt

    async def queue_historical_snapshot(service, task, kind, stage, request, root, source):
        frozen = source["apiMatchInput"]
        if unified:
            if getattr(ready, "legacy_match_snapshot", False):
                del frozen["matchMode"]
                frozen["scenarioGraph"] = True
                frozen["skillName"] = "mtx-match-api-interfaces"
            if getattr(ready, "transition_match_snapshot", False):
                frozen["skillName"] = "mtx-match-api-interfaces"
        else:
            from testing_agent.models.api_interface_match import ApiInterfaceMatchRun
            from testing_agent.services.api_interface_match_source import adopted_match_sources

            _, profile, _, _ = await adopted_match_sources(
                service.session,
                requirement_id=ready.rid,
                project_id=ready.pid,
                document_root=root,
            )
            frozen["profileRef"] = profile
            frozen.pop("matchMode")
            frozen["skillName"] = "mtx-match-api-interfaces"
            source.pop("apiInterfaceConfigRun")
        if prepare_frozen is not None:
            prepare_frozen(frozen)
        attempt = await queue_attempt(service, task, kind, stage, request, root, source)
        if not unified:
            service.session.add(ApiInterfaceMatchRun(run_id=attempt.id, requirement_id=ready.rid))
        return attempt

    with patch.object(ApiInterfaceMatch, "queue_attempt", queue_historical_snapshot):
        if unified:
            run = browser_post(
                ready, start_path, **params, **({"requestId": request_id} if request_id else {})
            )
        else:
            run = config_data(
                ready.api.post(
                    ready.bases["api"] + "/stages/interface_config/candidate-run",
                    headers=ready.headers,
                    json={"requestId": request_id or str(uuid4()), "connectionId": "llm", **params},
                ),
                202,
            )
            run["runId"] = run["attemptId"]
    match_worker_claim(ready, status=204)
    capture = unified and not (
        getattr(ready, "legacy_match_snapshot", False)
        or getattr(ready, "transition_match_snapshot", False)
    )
    if capture:
        match_worker_claim(ready, ["api_interface_match/1.0"], status=204)
    claim = match_worker_claim(
        ready, ["api_interface_capture/1.0" if capture else "api_interface_match/1.0"]
    )
    assert claim["attemptId"] == run["attemptId"]
    assert claim["currentStage"] == "match"
    response = ready.api.get(
        f"/internal/ai-worker/tasks/{claim['taskId']}/snapshot",
        headers=ready.worker_headers,
    )
    assert response.status_code == 200, response.text
    snapshot = response.json()["run"]["apiMatchInput"]
    version = next(
        (row["recordVersion"] for row in snapshot["catalog"] if row["interfaceId"] == interface_id),
        1,
    )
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
                        "candidateRef": {"interfaceId": interface_id, "recordVersion": version},
                        "fit": fit,
                        "evidenceIds": ["ev"],
                    }
                ],
            }
        ],
    }
    if capture:
        output["matchMode"] = "interface_capture"
    if edit is not None:
        edit(output)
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
    if unified:
        return read(ready, ready.match_url + f"/attempts/{run['attemptId']}")["attempt"], snapshot
    return read(ready, ready.match_url + f"/runs/{run['runId']}")["run"], snapshot


def seed_confirmed_match(ready, run, frozen):
    """Load the immutable range of a pre-cutover confirmation and its first queued attempt."""
    from support.generation import generation_services

    from testing_agent.domain.generation_root_fingerprints import fingerprint_root_input
    from testing_agent.models.api_interface_match import ApiInterfaceMatchConfirmation
    from testing_agent.repositories.ai_generate_task import AiGenerateTaskRepository
    from testing_agent.schemas.api_interface_match import StartMatch
    from testing_agent.services.api_interface_match_source import lock_selected_interfaces

    async def insert(session):
        bundle = generation_services(AiGenerateTaskRepository(session))
        match = ApiInterfaceMatch(bundle.chain, ready.rid, ready.user["userId"])
        command = StartMatch(requestId=uuid4(), connectionId="llm")
        async with match.transaction("execute") as parent:
            task = await match.ensure_task("api", parent)
            repositories, interfaces, summaries = await lock_selected_interfaces(
                session, task=task, interface_ids=["orders-create"]
            )
            key = "if_" + b"orders-create".hex()
            interfaces[0]["interfaceKey"] = key
            confirmation_id = uuid4().hex
            inputs = {
                field: frozen[field]
                for field in ("materialRef", "profileRef", "documentAttachmentIds", "catalogDigest")
            }
            context = {
                "schemaVersion": "api_match_context/1.0",
                "confirmationId": confirmation_id,
                "inputRefs": inputs,
                "interfaces": {
                    key: {
                        "interfaceId": "orders-create",
                        "recordVersion": summaries["orders-create"]["recordVersion"],
                        "definitionDigest": summaries["orders-create"]["definitionDigest"],
                        "actionIds": ["create"],
                        "automatic": True,
                    },
                },
                "scenarioIds": ["order"],
                "excludedScenarioIds": [row["scenarioId"] for row in run["scenarios"][1:]],
                "scenarios": run["scenarios"][:1],
                "evidence": run["evidence"],
                "coverageGaps": [
                    gap for gap in run["coverageGaps"] if gap["scenarioId"] == "order"
                ],
                "dependencies": [],
                "policyVersion": frozen["policyVersion"],
                "selections": {"create": run["selections"]["create"]},
                "repositoryCoverage": frozen["repositories"],
                "repositoryReviews": {},
            }
            frozen_source = {
                "taskId": task.task_id,
                "taskType": task.task_type,
                "requirementId": ready.rid,
                "sourceType": "interface_library",
                "apiWorkflowVersion": "api_three_stage/1.0",
                "softwareRepositories": repositories,
                "interfaces": interfaces,
                "apiMatchContext": context,
                "generationChainManaged": True,
                "requirement": {"requirementId": ready.rid, "name": task.name, "instruction": ""},
            }
            root = fingerprint_root_input("api_match_confirmation", frozen_source)
            context["scopeDigest"] = root.content_hash
            attempt = await match.queue_attempt(
                task, "api", "interface_extract", command, root, frozen_source
            )
            session.add(
                ApiInterfaceMatchConfirmation(
                    confirmation_id=confirmation_id,
                    run_id=run["runId"],
                    candidate_id=run["candidateId"],
                    confirmed_by=ready.user["userId"],
                    first_attempt_id=attempt.id,
                    scope_digest=root.content_hash,
                    snapshot_json={"inputs": inputs, "source": frozen_source},
                )
            )
            return {"confirmationId": confirmation_id, "extractionAttemptId": attempt.id}

    return run_in_app(ready, insert)


@pytest.mark.parametrize("api", ["sqlite", "mysql"], indirect=True)
def test_historical_confirmation_supports_frozen_downstream_and_import(
    api_match_ready, monkeypatch
):
    from dataclasses import replace

    from testing_agent.domain.generation_content_hash import generation_content_hash
    from testing_agent.services import api_interface_match_gate, generation_current_import_source

    ready = api_match_ready
    configured = ready.api.patch(
        "/v1/api-interfaces/orders-create",
        headers=ready.headers,
        json={
            "bodyType": "json",
            "headers": [{"name": "X-Tenant", "required": True}],
            "queryParams": [{"name": "expand", "required": False}],
            "bodySchema": {
                "type": "object",
                "required": ["order"],
                "properties": {
                    "order": {
                        "type": "object",
                        "required": ["customerId", "labels"],
                        "additionalProperties": False,
                        "properties": {
                            "customerId": {"type": "string"},
                            "labels": {"type": "array", "items": {"type": "string"}},
                        },
                    }
                },
            },
        },
    )
    assert configured.status_code == 200, configured.text
    request_id = str(uuid4())

    def precondition(output):
        output["scenarios"][0]["actions"][0]["preconditions"] = [
            {
                "constraintId": "requires-ready",
                "text": "已有就绪状态",
                "basisStatus": "explicit",
                "sourceBlockIds": ["B1"],
            }
        ]

    run, snapshot = simulated_match(ready, request_id=request_id, edit=precondition)
    assert snapshot["schemaVersion"] == "api_interface_match_input/1.0"
    assert run["eligibleScenarioIds"] == ["order"]
    assert run["selections"]["create"]["origin"] == "preselected"
    match_worker_claim(ready, ["api_match_context/1.0"], status=204)
    confirmed = seed_confirmed_match(ready, run, snapshot)
    extraction_base = ready.bases["api"] + "/stages/interface_extract"
    attempt_path = extraction_base + f"/attempts/{confirmed['extractionAttemptId']}"
    pending = read(ready, attempt_path)
    assert pending == {
        "attemptId": confirmed["extractionAttemptId"],
        "status": "pending",
        "candidateId": None,
        "confirmationId": confirmed["confirmationId"],
        "errorMessage": "",
    }
    current_match = read(ready, ready.match_url + "/runs/latest")["run"]
    assert current_match["confirmation"]["latestExtractionAttempt"] == pending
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
    extracted = {
        key: {
            "method": "POST",
            "path": "/orders",
            "headers": {"x-tenant": "string"},
            "query": {"expand": "string（必传）"},
            "json": {"order": {"customerId": "字符串", "labels": ["a", "b"]}},
        }
    }
    invalid = {
        "currentStage": "interface_extract",
        "stageStatus": "waiting_review",
        "configJson": {"apiExtraction": {key: {"method": "POST", "path": "/unrelated"}}},
    }
    worker_event(ready, claim, "progress", patch=True, expected_status=400, **invalid)
    duplicated_headers = deepcopy(extracted)
    duplicated_headers[key]["headers"]["X-Tenant"] = "duplicated synthetic header"
    worker_event(
        ready,
        claim,
        "progress",
        patch=True,
        expected_status=400,
        currentStage="interface_extract",
        stageStatus="waiting_review",
        configJson={"apiExtraction": duplicated_headers},
    )
    invalid = {
        **invalid,
        "configJson": {
            "apiExtraction": {
                key: {**extracted[key], "json": {"order": "订单对象的描述"}},
            }
        },
    }
    worker_event(ready, claim, "progress", patch=True, expected_status=400, **invalid)
    worker_event(
        ready,
        claim,
        "progress",
        patch=True,
        currentStage="interface_extract",
        stageStatus="waiting_review",
        configJson={"apiExtraction": extracted},
    )
    listing = read(ready, ready.bases["api"] + "/stages/interface_extract/candidates")
    completed_extraction = read(ready, attempt_path)
    assert completed_extraction == {
        **pending,
        "status": "success",
        "candidateId": listing["items"][0]["candidateId"],
    }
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
    ready.config_path = ready.bases["api"] + "/stages/interface_config"
    manual = config_view(
        ready,
        config_command(
            ready, "post", "/candidates", requestId=str(uuid4()), interfaceIds=["manual-only"]
        ),
        201,
    )
    config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, manual)), 200
    )
    config = api_interface_match_gate.get_settings()
    with monkeypatch.context() as gate:
        gate.setattr(
            api_interface_match_gate,
            "get_settings",
            lambda: replace(
                config,
                api_interface_match=replace(config.api_interface_match, generation_enabled=False),
            ),
        )
        rejected = ready.api.post(
            ready.bases["api"] + "/stages/api_design/candidate-run",
            headers=ready.headers,
            json={
                "connectionId": "llm",
                "requestId": str(uuid4()),
                "generationMode": "current",
            },
        )
        assert rejected.status_code == 409, rejected.text
        assert rejected.json()["data"]["reason"] == "api_interface_match_disabled"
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
                        "patch": {
                            "query": [{"op": "remove", "path": "/expand"}],
                            "json": [
                                {"op": "replace", "path": "/order/labels/1", "value": "x"},
                                {"op": "remove", "path": "/order/labels/0"},
                            ],
                        },
                        "expected": {"statusClass": "2xx"},
                    },
                    {
                        "id": "missing-header-design",
                        "title": "缺少租户头",
                        "intent": "缺少必要租户头时拒绝请求",
                        "basis": {},
                        "patch": {"headers": [{"op": "remove", "path": "/x-tenant"}]},
                        "expected": {"statusClass": "4xx"},
                    },
                ],
            }
        },
    }
    coverage = {
        "schemaVersion": "api_match_design_coverage/1.0",
        "cases": [
            {"designCaseId": case_id, "actionIds": ["create"], "constraintIds": []}
            for case_id in ("create-design", "missing-header-design")
        ],
    }
    invalid_design = deepcopy(design_value)
    invalid_design["interfaces"][key]["cases"][0]["patch"]["json"].append(
        {"op": "remove", "path": "/order/customerId"}
    )
    worker_event(
        ready,
        design_claim,
        "progress",
        patch=True,
        expected_status=400,
        currentStage="api_design",
        stageStatus="waiting_review",
        configJson={"apiDesign": invalid_design, "apiExtraction": extracted},
        resultSummaryJson={"apiMatchDesignCoverage": coverage},
    )
    worker_event(
        ready,
        design_claim,
        "progress",
        patch=True,
        currentStage="api_design",
        stageStatus="waiting_review",
        configJson={
            "apiDesign": design_value,
            "apiExtraction": extracted,
        },
        resultSummaryJson={
            "apiMatchDesignCoverage": {
                **coverage,
                "cases": [
                    {**coverage["cases"][0], "constraintIds": ["requires-ready"]},
                    coverage["cases"][1],
                ],
            }
        },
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
                    "headers": {"X-Tenant": "synthetic-tenant"},
                    "bodyType": "json",
                    "bodyJson": {"order": {"customerId": "customer", "labels": ["x"]}},
                    "assertRules": [
                        {
                            "name": "status lower",
                            "assertSource": "status_code",
                            "comparator": "gte",
                            "expectedValue": "200",
                        },
                        {
                            "name": "status upper",
                            "assertSource": "status_code",
                            "comparator": "lt",
                            "expectedValue": "300",
                        },
                    ],
                }
            ]
        },
        allow_unicode=True,
    )
    payload = yaml_module.safe_load(yaml_cases)
    negative = deepcopy(payload["cases"][0])
    negative.update(
        name="缺少租户头",
        description="缺少必要租户头时拒绝请求",
        orderNo=2,
        headers={},
        query={"expand": "details"},
        bodyJson={"order": {"customerId": "customer", "labels": ["a", "b"]}},
    )
    negative["assertRules"][0]["expectedValue"] = "400"
    negative["assertRules"][1]["expectedValue"] = "500"
    payload["cases"].append(negative)
    yaml_cases = yaml_module.safe_dump(payload, allow_unicode=True)
    sidecar = {
        "schemaVersion": "api_match_case_sources/1.0",
        "cases": [
            {
                **row,
                "caseOrderNo": order,
                "interfaceKey": key,
                "interfaceId": "orders-create",
                "recordVersion": configured.json()["data"]["version"],
            }
            for order, row in enumerate(coverage["cases"], start=1)
        ],
    }
    missing_status = yaml_module.safe_load(yaml_cases)
    missing_status["cases"][0].pop("assertRules")
    worker_event(
        ready,
        generator_claim,
        "completed",
        expected_status=400,
        status="success",
        resultYaml=yaml_module.safe_dump(missing_status),
        configJson={
            "apiDesign": design_value,
            "apiExtraction": extracted,
        },
        resultSummaryJson={"apiMatchCaseSources": sidecar},
    )
    invalid_request = yaml_module.safe_load(yaml_cases)
    invalid_order = invalid_request["cases"][0]["bodyJson"]["order"]
    del invalid_order["customerId"]
    invalid_order["inventedField"] = True
    invalid_yaml = yaml_module.safe_dump(invalid_request)
    worker_event(
        ready,
        generator_claim,
        "completed",
        expected_status=400,
        status="success",
        resultYaml=invalid_yaml,
        configJson={"apiDesign": design_value, "apiExtraction": extracted},
        resultSummaryJson={"apiMatchCaseSources": sidecar},
    )
    retained_header = deepcopy(payload)
    retained_header["cases"][1]["headers"] = {"X-TENANT": "synthetic-tenant"}
    retained_header_yaml = yaml_module.safe_dump(retained_header)
    worker_event(
        ready,
        generator_claim,
        "completed",
        expected_status=400,
        status="success",
        resultYaml=retained_header_yaml,
        configJson={"apiDesign": design_value, "apiExtraction": extracted},
        resultSummaryJson={"apiMatchCaseSources": sidecar},
    )
    worker_event(
        ready,
        generator_claim,
        "completed",
        status="success",
        resultYaml=yaml_cases,
        configJson={
            "apiDesign": design_value,
            "apiExtraction": extracted,
        },
        resultSummaryJson={"apiMatchCaseSources": sidecar},
    )
    listing = read(ready, ready.bases["api"] + "/stages/generate/candidates")
    generated_candidate = listing["items"][0]
    stage_url = ready.bases["api"] + "/stages/generate"

    async def seed_legacy_payload(session, content, *, adopted=False):
        # Keep all stored hashes consistent to exercise semantic revalidation on read.
        candidate = await session.get(AiGenerationCandidate, generated_candidate["candidateId"])
        rows = [candidate]
        if adopted:
            rows.append(await session.get(AiGenerationStageContent, candidate.stage_id))
        content_hash = generation_content_hash(content, "yaml")
        for row in rows:
            row.content = content
            row.content_hash = content_hash
            context = row.context_json
            row.context_json = {
                **context,
                "apiMatchCaseSources": {
                    **context["apiMatchCaseSources"],
                    "contentHash": content_hash,
                },
            }
        await session.commit()

    run_in_app(ready, partial(seed_legacy_payload, content=retained_header_yaml))
    blocked_adoption = ready.api.post(
        stage_url + "/adoption",
        headers=ready.headers,
        json={
            "action": "adopt",
            "candidateId": generated_candidate["candidateId"],
            "expectedCandidateToken": generated_candidate["candidateToken"],
            "expectedAttemptId": generated_candidate["currentAttemptId"],
            "expectedCurrentToken": read(ready, stage_url + "/current")["currentToken"],
            "requestId": str(uuid4()),
        },
    )
    assert blocked_adoption.status_code == 400, blocked_adoption.text
    assert blocked_adoption.json()["data"]["reason"] == "source_stale"
    run_in_app(ready, partial(seed_legacy_payload, content=yaml_cases))
    token = adopt(ready, generated_candidate, "api", "generate")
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
    assert result["apiMatchCaseSources"]["cases"][0]["constraintIds"] == []
    assert result["apiMatchCaseSources"]["coverageGaps"] == [
        {
            "interfaceKey": key,
            "actionId": "create",
            "constraintId": "requires-ready",
            "code": "constraint_not_covered",
        }
    ]
    import_body = {
        "requestId": str(uuid4()),
        "expectedCurrentToken": token,
        "targetId": target,
        "expectedLineageHash": result["fullLineageHash"],
        "previewToken": result["previewToken"],
    }
    run_in_app(ready, partial(seed_legacy_payload, content=retained_header_yaml, adopted=True))
    with monkeypatch.context() as legacy:
        # A preview from before the stricter validator can still have a valid signature.
        legacy.setattr(
            generation_current_import_source,
            "validate_saved_api_match_artifact",
            lambda stage, content, snapshot, context: context,
        )
        legacy_preview = ready.api.post(
            url + "/import-preview",
            headers=ready.headers,
            json={"expectedCurrentToken": token, "targetId": target},
        )
    assert legacy_preview.status_code == 200, legacy_preview.text
    legacy_result = legacy_preview.json()["data"]
    blocked_import = ready.api.post(
        url + "/import",
        headers=ready.headers,
        json={
            **import_body,
            "expectedLineageHash": legacy_result["fullLineageHash"],
            "previewToken": legacy_result["previewToken"],
        },
    )
    assert blocked_import.status_code == 400, blocked_import.text
    assert blocked_import.json()["data"]["reason"] == "source_stale"
    run_in_app(ready, partial(seed_legacy_payload, content=yaml_cases, adopted=True))
    imported = ready.api.post(url + "/import", headers=ready.headers, json=import_body)
    assert imported.status_code == 200, imported.text
    case_ids = set(imported.json()["data"]["changedCaseIds"])
    record_view = imported.json()["data"]["importRecords"][0]
    import_path = stage_url + f"/imports/{record_view['importId']}"
    assert read(ready, import_path) == record_view
    assert record_view["sourceCandidateId"] == generated_candidate["candidateId"]
    assert len(case_ids) == 2 and set(record_view["apiMatchCaseSources"]) == case_ids
    assert {entry["designCaseId"] for entry in record_view["apiMatchCaseSources"].values()} == {
        "create-design",
        "missing-header-design",
    }
    assert {entry["interfaceId"] for entry in record_view["apiMatchCaseSources"].values()} == {
        "orders-create"
    }
    assert record_view["apiMatchCoverageGaps"] == result["apiMatchCaseSources"]["coverageGaps"]
    replay_import = ready.api.post(url + "/import", headers=ready.headers, json=import_body)
    assert replay_import.json()["data"] == {**imported.json()["data"], "replayed": True}
    _, outsider = account(ready.api, "match-receipt-outsider")
    other_project = project(ready.api, ready.headers, "receipt-other-project")
    other_req = requirement(ready.api, ready.headers, other_project)
    for path in (attempt_path, import_path):
        assert ready.api.get(path, headers=outsider).status_code == 403
        assert (
            ready.api.get(
                path.replace(f"/requirements/{ready.rid}/", f"/requirements/{other_req}/"),
                headers=ready.headers,
            ).status_code
            == 404
        )

    async def evidence(session):
        from testing_agent.models.ai_generate_import import AiGenerateImport

        row = await session.scalar(
            sa.select(AiGenerateImport).where(AiGenerateImport.target_id == target)
        )
        return row.source_snapshot_json

    record = run_in_app(ready, evidence)
    assert record["apiMatchContext"]["confirmationId"] == confirmed["confirmationId"]
    assert record["apiMatchCaseSources"] == record_view["apiMatchCaseSources"]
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
    manual_attempt_view = read(ready, extraction_base + f"/attempts/{manual_claim['attemptId']}")
    assert manual_attempt_view["confirmationId"] is None
    assert manual_attempt_view["status"] == "claimed"

    async def newer_history(session):
        candidate = await session.get(AiGenerationCandidate, completed_extraction["candidateId"])
        for number in range(21):
            session.add(
                AiGenerationCandidate(
                    candidate_id=f"synthetic-newer-extraction-{number}",
                    snapshot_id=f"synthetic-newer-snapshot-{number}",
                    chain_id=candidate.chain_id,
                    stage_id=candidate.stage_id,
                    content=candidate.content,
                    format=candidate.format,
                    candidate_token=str(uuid4()),
                    disposition="available",
                    generation_mode="trial",
                    created_by=ready.user["userId"],
                    created_at=datetime.now(UTC) + timedelta(seconds=1),
                )
            )
        await session.commit()

    run_in_app(ready, newer_history)
    first_page = read(ready, extraction_base + "/candidates?page=1&pageSize=20")
    assert completed_extraction["candidateId"] not in {
        item["candidateId"] for item in first_page["items"]
    }
    assert read(ready, attempt_path) == completed_extraction
    historical_match = read(ready, ready.match_url + f"/runs/{run['runId']}")["run"]
    assert historical_match["confirmation"]["latestExtractionAttempt"] == completed_extraction


@pytest.mark.parametrize("api", ["mysql"], indirect=True)
@pytest.mark.parametrize("operation", ["association", "rebind"])
@pytest.mark.parametrize("change", ["unchanged", "token", "security", "revoked"])
def test_match_mysql_gitlab_revalidation_detects_same_second_change(
    workflow, monkeypatch, operation, change
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from testing_agent.models.requirement_software_repository import RequirementSoftwareRepository
    from testing_agent.services.integration_connection import IntegrationConnectionService

    ready = workflow
    entered, release = Event(), Event()
    instance = "https://gitlab.auth-fixture.example"
    same_second = datetime(2026, 1, 1, 0, 0, 1, tzinfo=UTC)

    async def seed(session):
        session.add_all(
            [
                IntegrationConnection(
                    connection_id="gitlab-version-fixture",
                    user_id=ready.user["userId"],
                    provider="gitlab",
                    project_id=ready.pid,
                    name="test-gitlab",
                    base_url=instance,
                    auth_type="personal_access_token",
                    access_token="synthetic-old",
                    updated_at=same_second + timedelta(microseconds=100_000),
                ),
                SoftwareRepository(
                    software_repository_id="binding-version-fixture",
                    project_id=ready.pid,
                    name="original",
                    repository_project_id="old",
                    repository_group_id="team",
                    repository_instance_key=instance_key(instance),
                    repository_instance_url=instance,
                    repository_path="team/old",
                    repository_name="old",
                    created_by_user_id=ready.user["userId"],
                ),
            ]
        )
        await session.flush()
        session.add(
            RequirementSoftwareRepository(
                requirement_id=ready.rid,
                software_repository_id="binding-version-fixture",
                branch="main",
                baseline_branch="release",
                created_by_user_id=ready.user["userId"],
            )
        )
        await session.commit()

    run_in_app(ready, seed)

    async def pause():
        entered.set()
        assert await asyncio.to_thread(release.wait, 10)

    async def branch(self, connection_id, project_id, repository_id, branch, *, user_id):
        if branch == "feature/synthetic":
            await pause()
        return {"name": branch}

    async def scope(self, connection_id, project_id, group_id, repository_id, *, user_id):
        return repository_id

    async def project_info(self, connection_id, project_id, repository_id, *, user_id):
        await pause()
        return {"pathWithNamespace": "team/new"}

    async def mutate(session):
        query = sa.select(IntegrationConnection).where(
            IntegrationConnection.connection_id == "gitlab-version-fixture"
        )
        connection = await session.scalar(query)
        original = connection.updated_at
        changes = {
            "token": {"access_token": "synthetic-new"},
            "security": {"extra_json": {"insecureSkipVerify": True}},
            "revoked": {"status": "auth_failed"},
            "unchanged": {},
        }[change]
        if changes:
            await session.execute(
                sa.update(IntegrationConnection)
                .where(IntegrationConnection.id == connection.id)
                .values(**changes, updated_at=same_second + timedelta(microseconds=200_000))
            )
            await session.commit()
        return original, await session.scalar(
            query.with_only_columns(IntegrationConnection.updated_at)
        )

    service = IntegrationConnectionService
    monkeypatch.setattr(service, "get_gitlab_branch", branch)
    monkeypatch.setattr(service, "ensure_gitlab_repository_scope", scope)
    monkeypatch.setattr(service, "get_gitlab_project", project_info)
    repos = f"/v1/requirements/{ready.rid}/software-repositories"
    repo = "/v1/software-repositories/binding-version-fixture"
    payload = {
        "name": "renamed",
        "repository": {
            "connectionId": "gitlab-version-fixture",
            "groupId": "team",
            "repositoryId": "new",
        },
    }
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(
            ready.api.patch,
            repos + "/binding-version-fixture" if operation == "association" else repo,
            headers=ready.headers,
            json={"branch": "feature/synthetic", "baselineBranch": "baseline"}
            if operation == "association"
            else payload,
        )
        try:
            assert entered.wait(10)
            before, after = run_in_app(ready, mutate)
            assert before == after
        finally:
            release.set()
        response = pending.result(timeout=12)
    association = read(ready, repos)["items"][0]
    current = read(ready, repo)
    if change == "unchanged":
        assert response.status_code == 200, response.text
        if operation == "association":
            assert (association["branch"], association["baselineBranch"]) == (
                "feature/synthetic",
                "baseline",
            )
        else:
            assert (association["branch"], association["baselineBranch"]) == ("", "")
            assert current["repository"]["projectId"] == "new"
    else:
        assert response.status_code == (400 if change == "revoked" else 409), response.text
        assert response.json()["code"] == (3403 if change == "revoked" else 3820)
        assert (association["branch"], association["baselineBranch"]) == ("main", "release")
        assert current["name"] == "original" and current["repository"]["projectId"] == "old"
        assert "synthetic-old" not in response.text and "synthetic-new" not in response.text


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_history_seed_locates_its_exact_run_and_retry_scope(config_ready):
    ready = config_ready
    viewer = add_viewer(ready)
    history = ready.config_path + "/legacy-sources"

    def confirmed_failure():
        run, frozen = simulated_match(ready)
        confirmed = seed_confirmed_match(ready, run, frozen)
        claim = match_worker_claim(ready, ["api_match_context/1.0"])
        assert claim["attemptId"] == confirmed["extractionAttemptId"]
        worker_event(ready, claim, "started")
        worker_event(ready, claim, "completed", status="failed", errorMessage="synthetic")
        return run["runId"], confirmed["confirmationId"], claim["attemptId"]

    run_a, confirmation_a, attempt_a = confirmed_failure()
    slot = read(ready, ready.config_path + "/current", headers=viewer)
    assert slot["legacyMatchRunId"] is None
    assert slot["legacySeed"]["runId"] == run_a
    assert slot["legacySeed"]["confirmationId"] == confirmation_a

    run_b, confirmation_b, attempt_b = confirmed_failure()
    assert read(ready, ready.match_url + "/runs/latest", headers=viewer)["run"]["runId"] == run_b
    expected = {confirmation_a: run_a, confirmation_b: run_b}
    for page in (1, 2):
        result = read(ready, f"{history}?page={page}&pageSize=1", headers=viewer)
        assert result["total"] == 2 and len(result["items"]) == 1
        item = result["items"][0]
        assert item["runId"] == expected.pop(item["confirmationId"])

    exact_path = ready.match_url + f"/runs/{run_a}"
    exact = read(ready, exact_path, headers=viewer)["run"]["confirmation"]
    assert exact["confirmationId"] == confirmation_a
    assert exact["latestExtractionAttempt"]["attemptId"] == attempt_a
    _, outsider = account(ready.api, "history-seed-outsider")
    for path in (history, exact_path):
        assert ready.api.get(path, headers=outsider).status_code == 403

    other_project = project(ready.api, ready.headers, "other-history-project")
    other_req = requirement(ready.api, ready.headers, other_project)
    assert read(ready, history.replace(ready.rid, other_req))["items"] == []
    assert (
        ready.api.get(exact_path.replace(ready.rid, other_req), headers=ready.headers).status_code
        == 404
    )

    retry_path = f"/confirmations/{confirmation_a}/retry-extraction"
    retry_body = {"requestId": str(uuid4()), "connectionId": "llm", "failedAttemptId": attempt_a}
    assert (
        ready.api.post(ready.match_url + retry_path, headers=viewer, json=retry_body).status_code
        == 403
    )
    assert (
        browser_post(ready, retry_path, status=409, **{**retry_body, "failedAttemptId": attempt_b})[
            "reason"
        ]
        == "extraction_not_failed"
    )
    retry = browser_post(ready, retry_path, **retry_body)
    assert retry["runId"] == run_a and retry["confirmationId"] == confirmation_a
    assert retry["extractionAttemptId"] != attempt_a
    assert browser_post(ready, retry_path, **retry_body) == {**retry, "replayed": True}


def test_match_retry_extract_and_stop_stale_queue(api_match_ready):
    from testing_agent.models.api_interface import ApiInterface

    ready = api_match_ready
    run, frozen = simulated_match(ready)
    confirmed = seed_confirmed_match(ready, run, frozen)
    claim = match_worker_claim(ready, ["api_match_context/1.0"])
    worker_event(ready, claim, "started")
    worker_event(
        ready, claim, "completed", status="failed", errorMessage="worker-only synthetic credential"
    )
    attempt_url = ready.bases["api"] + "/stages/interface_extract/attempts/" + claim["attemptId"]
    failed = read(ready, attempt_url)
    assert failed == {
        "attemptId": claim["attemptId"],
        "status": "failed",
        "candidateId": None,
        "confirmationId": confirmed["confirmationId"],
        "errorMessage": "接口提取失败，请重试",
    }
    match_view = read(ready, ready.match_url + "/runs/latest")["run"]
    assert match_view["confirmation"]["latestExtractionAttempt"] == failed
    path = f"/confirmations/{confirmed['confirmationId']}/retry-extraction"
    body = {"requestId": str(uuid4()), "failedAttemptId": claim["attemptId"]}
    retry = browser_post(ready, path, **body)
    assert retry["extractionAttemptId"] != claim["attemptId"]
    assert retry["requirementId"] == ready.rid and retry["requestId"] == body["requestId"]
    assert retry["runId"] == run["runId"] and retry["candidateId"] == run["candidateId"]
    assert browser_post(ready, path, **body) == {**retry, "replayed": True}
    match_view = read(ready, ready.match_url + "/runs/latest")["run"]
    assert match_view["confirmation"]["latestExtractionAttempt"] == {
        **failed,
        "attemptId": retry["extractionAttemptId"],
        "status": "pending",
        "errorMessage": "",
    }
    assert read(ready, attempt_url) == failed

    async def edit_interface(session):
        await session.execute(sa.update(ApiInterface).values(version=2))
        await session.commit()

    run_in_app(ready, edit_interface)
    match_worker_claim(ready, ["api_match_context/1.0"], status=204)
    latest = read(ready, ready.match_url + "/runs/latest")["run"]
    assert latest["freshness"] == "needs_review"
    assert latest["confirmation"]["confirmationId"] == retry["confirmationId"]


@pytest.mark.parametrize("api_match_ready", ["scoped_gaps"], indirect=True)
@pytest.mark.parametrize(
    "invalid",
    [
        "action_scenario",
        "action_peer",
        "top_constraint",
        "scenario_scenario",
        "implicit_action_constraint",
        "action_evidence",
        "scenario_evidence",
        "top_evidence",
        None,
    ],
)
def test_match_http_preserves_gap_container_scope(api_match_ready, invalid):
    ready = api_match_ready

    def edit(output):
        order = output["scenarios"][0]
        order["sourceBlockIds"] = ["B1", "B2"]
        authorize = {
            "actionId": "authorize",
            "order": 1,
            "verb": "核对",
            "object": "用户授权",
            "required": True,
            "sourceBlockIds": ["B2"],
            "preconditions": [
                {
                    "constraintId": "owned-by-authorize",
                    "text": "核对用户授权",
                    "basisStatus": "explicit",
                    "sourceBlockIds": ["B2"],
                }
            ],
        }
        other = {
            "scenarioId": "other-scenario",
            "title": "授权",
            "sourceBlockIds": ["B2"],
            "actions": [authorize],
        }
        output["scenarios"].append(other)
        output["evidence"].append(
            {"evidenceId": "ev-auth", "sourceBlockId": "B2", "quote": "核对用户授权"}
        )
        output["actionMatches"].append({"actionId": "authorize", "assessments": []})
        order_gap = {"scenarioId": "order", "code": "cross_request_data", "detail": "传值"}
        auth_gap = {
            "scenarioId": "other-scenario",
            "actionId": "authorize",
            "constraintId": "owned-by-authorize",
            "evidenceIds": ["ev-auth"],
            "code": "insufficient_evidence",
            "detail": "核对授权",
        }
        match = output["actionMatches"][0]
        if invalid == "action_scenario":
            match.update(assessments=[], unresolved=[{**auth_gap, "code": "limit_reached"}])
        elif invalid == "top_constraint":
            output["coverageGaps"] = [
                {
                    **order_gap,
                    "code": "insufficient_evidence",
                    "actionId": "create",
                    "constraintId": "owned-by-authorize",
                }
            ]
        elif invalid == "scenario_scenario":
            order["unresolved"] = [auth_gap]
        elif invalid in {"action_peer", "implicit_action_constraint"}:
            order["actions"].append({**authorize, "order": 2})
            output["scenarios"].remove(other)
            gap = {**order_gap, "constraintId": "owned-by-authorize"}
            if invalid == "action_peer":
                gap["actionId"] = "authorize"
            match["unresolved"] = [gap]
        elif invalid == "action_evidence":
            match["unresolved"] = [{**order_gap, "evidenceIds": ["ev-auth"]}]
        elif invalid == "scenario_evidence":
            other["unresolved"] = [{**auth_gap, "evidenceIds": ["ev"]}]
        elif invalid == "top_evidence":
            output["coverageGaps"] = [{**auth_gap, "evidenceIds": ["ev"]}]
        else:
            match["unresolved"] = [order_gap]
            order["unresolved"] = [{**order_gap, "actionId": "create", "evidenceIds": ["ev-auth"]}]
            other["unresolved"] = [auth_gap]
            output["coverageGaps"] = [order_gap, auth_gap]

    run, frozen = simulated_match(ready, edit=edit)
    if invalid:
        assert run["status"] == "failed"
        assert "candidateId" not in run
        assert "confirmation" not in run
        match_worker_claim(ready, ["api_match_context/1.0"], status=204)
        return

    assert run["selections"]["create"]["origin"] == "preselected"
    assert "actionId" not in run["actionMatches"][0]["unresolved"][0]
    assert run["eligibleScenarioIds"] == ["order"]
    confirmed = seed_confirmed_match(ready, run, frozen)
    claim = match_worker_claim(ready, ["api_match_context/1.0"])
    assert claim["attemptId"] == confirmed["extractionAttemptId"]
    response = ready.api.get(
        f"/internal/ai-worker/tasks/{claim['taskId']}/snapshot", headers=ready.worker_headers
    )
    assert response.status_code == 200, response.text
    context = response.json()["run"]["apiMatchContext"]
    assert context["scenarioIds"] == ["order"]
    assert context["excludedScenarioIds"] == ["other-scenario"]
    assert context["scenarios"] == [run["scenarios"][0]]
    assert context["coverageGaps"] == [run["coverageGaps"][0]]
    assert set(context["selections"]) == {"create"}


@pytest.mark.parametrize(
    ("truncated", "has_candidate", "status"),
    [(True, False, "search_incomplete"), (True, True, "needs_choice"), (False, False, "unmatched")],
)
def test_match_http_publish_worker_comparison_limit(
    api_match_ready, truncated, has_candidate, status
):
    def edit(output):
        match = output["actionMatches"][0]
        if not has_candidate:
            match["assessments"] = []
        if truncated:
            # The v1 action-gap row emitted by the Worker for its 20-candidate cap.
            match["unresolved"] = [
                {
                    "code": "limit_reached",
                    "scenarioId": "order",
                    "actionId": "create",
                    "evidenceIds": [],
                    "detail": "候选超过单动作 20 条比较上限，需人工核对其余目录",
                }
            ]

    run, _ = simulated_match(api_match_ready, edit=edit)
    match = run["actionMatches"][0]
    assert match["matchStatus"] == status
    assert bool(match["unresolved"]) is truncated
    assert "preselectedRef" not in match
    assert run["eligibleScenarioIds"] == []


@pytest.mark.parametrize(
    ("pointer", "accepted"),
    [
        (None, True),
        ("/responseSummary/status", True),
        ("/responseSummary/missing", False),
        ("/tags/0", False),
        ("/definitionDigest", False),
        ("/responseSummary/~2", False),
    ],
)
def test_match_http_resolves_interface_evidence_against_its_candidate(
    api_match_ready, pointer, accepted
):
    def edit(output):
        difference = {"dimension": "response", "judgment": "supports", "note": "合成接口摘要证据"}
        if pointer is not None:
            difference["fieldPath"] = pointer
        output["actionMatches"][0]["assessments"][0]["differences"] = [difference]

    run, _ = simulated_match(api_match_ready, edit=edit)
    assert run["status"] == ("awaiting_confirmation" if accepted else "failed")
    if accepted:
        assert (
            run["actionMatches"][0]["assessments"][0]["differences"][0]["note"]
            == "合成接口摘要证据"
        )
    else:
        assert "candidateId" not in run


# ---- unified interface configuration ----


@pytest.fixture
def config_ready(api_match_ready, monkeypatch):
    ready = api_match_ready
    settings = api_interface_match_gate.get_settings()
    enabled = replace(
        settings,
        api_interface_match=replace(settings.api_interface_match, unified_config_enabled=True),
    )
    monkeypatch.setattr(api_interface_config, "get_settings", lambda: enabled)
    monkeypatch.setattr(api_interface_config_state, "get_settings", lambda: enabled)
    ready.config_path = ready.bases["api"] + "/stages/interface_config"
    return ready


def config_command(ready, method, path, *, headers=None, **data):
    return getattr(ready.api, method)(
        ready.config_path + path, headers=headers or ready.headers, json=data
    )


def config_data(response, status):
    assert response.status_code == status, response.text
    return response.json()["data"]


def config_view(ready, response, status):
    """Read the saved candidate detail after a receipt that only names identity and version."""
    return config_saved(ready, config_data(response, status))


def config_saved(ready, receipt):
    """Read the candidate detail a write receipt now refers to instead of embedding."""
    return read(ready, ready.config_path + "/candidates/" + receipt["candidateId"])


def config_edit_version(item):
    return {
        "expectedCandidateToken": item["candidateToken"],
        "expectedAttemptId": item["currentAttemptId"],
    }


def config_review_body(ready, candidate, **options):
    slot = read(ready, ready.config_path + "/current")
    return {
        "requestId": str(uuid4()),
        "action": "adopt",
        "candidateId": candidate["candidateId"],
        "expectedCurrentToken": slot["currentToken"],
        **config_edit_version(candidate),
        **options,
    }


@pytest.fixture
def dfmr_candidate(config_ready):
    ready = config_ready
    ready.legacy_match_snapshot = True
    integer = {"type": "integer"}
    state = {"type": "string"}
    response_properties = {"id": integer, "status": state, "uploaded": {"type": "boolean"}}
    task = {"type": "object", "properties": response_properties}

    def response(shape):
        return {"allOf": [{"type": "object"}, {"properties": {"metadata": shape}}]}

    ids = {
        "create": ("POST", "/tasks", "none", None, response(task)),
        "detail": ("GET", "/tasks/{id}", "none", None, response(task)),
        "jobs": (
            "POST",
            "/tasks/{id}/jobs",
            "none",
            None,
            response({"type": "array", "items": task}),
        ),
        "collect": (
            "POST",
            "/tasks/{id}/video-data",
            "json",
            {
                "allOf": [
                    {"type": "object"},
                    {"properties": {"jobId": integer}, "required": ["jobId"]},
                ]
            },
            response(task),
        ),
        "check": ("GET", "/video-data/{dataId}", "none", None, response(task)),
        "slice": ("POST", "/video-data/slice/{dataId}", "none", None, response(task)),
    }

    async def seed(session):
        for name, (method, path, kind, body, schema) in ids.items():
            session.add(
                ApiInterface(
                    interface_id=name,
                    software_repository_id="frontend-binding",
                    name=name,
                    method=method,
                    path=path,
                    path_key=path_key(path),
                    path_params_json=[
                        {"name": key, "type": "integer", "required": True}
                        for key in ("id", "dataId")
                        if name != "detail" and "{" + key + "}" in path
                    ],
                    body_type=kind,
                    body_schema_json=body,
                    response_schema_json=schema,
                )
            )
        await session.commit()

    run_in_app(ready, seed)
    return ready, list(ids)


def scenario_payload(name, steps, edges, *, conditions=(), inputs=()):
    return {
        "scenarioId": name,
        "title": name,
        "targetStepId": steps[-1],
        "steps": [{"stepId": step, "interfaceId": step, "source": "manual"} for step in steps],
        "dependencies": [
            {
                "dependencyId": f"data-{index}",
                "fromStepId": start,
                "toStepId": end,
                "kind": "data",
                "binding": {"fromPointer": origin, "toPointer": target},
            }
            for index, (start, end, origin, target) in enumerate(edges)
        ]
        + [
            {
                "dependencyId": f"state-{index}",
                "fromStepId": start,
                "toStepId": end,
                "kind": "state",
                "condition": {"pointer": pointer, "equals": value},
            }
            for index, (start, end, pointer, value) in enumerate(conditions)
        ],
        "inputs": list(inputs),
    }


def test_dependency_graph_adopt_import_freezes_dfmr_shapes_and_worker_capability(
    dfmr_candidate, tmp_path
):
    ready, identifiers = dfmr_candidate
    version = "api_dependency_graph/1.0"
    detail = scenario_payload(
        "task-detail", ["create", "detail"], [("create", "detail", "/metadata/id", "/path/id")]
    )
    slicing = scenario_payload(
        "collect-slice",
        ["create", "jobs", "collect", "check", "slice"],
        [
            ("create", "jobs", "/metadata/id", "/path/id"),
            ("create", "collect", "/metadata/id", "/path/id"),
            ("jobs", "collect", "/metadata/0/id", "/body/jobId"),
            ("collect", "check", "/metadata/id", "/path/dataId"),
            ("collect", "slice", "/metadata/id", "/path/dataId"),
        ],
        conditions=[("check", "slice", "/metadata/status", "READY")],
    )
    draft = scenario_payload(
        "missing",
        ["detail"],
        [],
        inputs=[
            {"name": "externalTaskId", "stepId": "detail", "toPointer": "/path/id"},
        ],
    )
    incomplete = scenario_payload("needs-input", ["detail"], [])
    graph = {"schemaVersion": version, "scenarios": [detail, slicing, draft, incomplete]}
    create = {"requestId": str(uuid4()), "interfaceIds": identifiers, "graph": graph}
    candidate = config_view(ready, config_command(ready, "post", "/candidates", **create), 201)
    checked = candidate["interfaceConfig"]["validation"]["scenarios"]
    assert [(entry["scenarioId"], entry["status"]) for entry in checked] == [
        ("task-detail", "ready"),
        ("collect-slice", "ready"),
        ("missing", "ready"),
        ("needs-input", "incomplete"),
    ]
    assert checked[1]["executionOrder"] == ["create", "jobs", "collect", "check", "slice"]
    assert checked[3]["gaps"][0]["field"] == "/path/id"
    path = "/candidates/" + candidate["candidateId"]
    saved = candidate["interfaceConfig"]["graph"]
    saved["scenarios"][0]["steps"][0]["position"] = {"x": 45, "y": 60}
    command = {"requestId": str(uuid4()), **config_edit_version(candidate), "graph": saved}
    candidate = config_view(ready, config_command(ready, "patch", path, **command), 200)
    assert read(ready, ready.config_path + path)["interfaceConfig"]["graph"] == saved
    assert config_data(config_command(ready, "patch", path, **command), 200)["replayed"]
    assert (
        config_data(
            config_command(ready, "patch", path, **{**command, "requestId": str(uuid4())}), 409
        )["reason"]
        == "concurrent_change"
    )
    cycle = deepcopy(saved)
    cycle["scenarios"][0]["dependencies"].append(
        {"dependencyId": "back", "fromStepId": "detail", "toStepId": "create", "kind": "sequence"}
    )
    rejected = config_data(
        config_command(
            ready,
            "patch",
            path,
            requestId=str(uuid4()),
            graph=cycle,
            **config_edit_version(candidate),
        ),
        400,
    )
    assert rejected["reason"] == "invalid_dependency_graph"
    assert rejected["validation"]["scenarios"][0]["gaps"][0]["code"] == "dependency_cycle"
    adopted = config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, candidate)), 200
    )
    source = {"candidateId": candidate["candidateId"], "contentToken": adopted["contentToken"]}

    # Editing the interface library after adoption does not mutate the scenario plan.
    async def edit_library(session):
        await session.execute(
            sa.update(ApiInterface)
            .where(ApiInterface.interface_id == "jobs")
            .values(response_schema_json={"type": "object"}, version=2)
        )
        await session.commit()

    run_in_app(ready, edit_library)
    env = config_data(
        ready.api.post(
            f"/v1/projects/{ready.pid}/api-environments",
            headers=ready.headers,
            json={"name": "fixture", "baseUrl": "http://127.0.0.1:18080"},
        ),
        200,
    )["environmentId"]
    _, outsider = account(ready.api, "scenario-outsider")
    assert (
        config_command(
            ready,
            "post",
            "/scenario-collection/import",
            headers=outsider,
            **source,
            scenarioId="collect-slice",
            requestId=str(uuid4()),
            name="denied",
        ).status_code
        == 403
    )
    assert (
        config_data(
            config_command(
                ready, "post", "/scenario-collection/preview", **source, scenarioId="needs-input"
            ),
            409,
        )["reason"]
        == "scenario_incomplete"
    )
    for scenario in ("task-detail", "collect-slice", "missing"):
        values = {**source, "scenarioId": scenario}
        preview = config_data(
            config_command(ready, "post", "/scenario-collection/preview", **values), 200
        )
        if scenario == "collect-slice":
            assert preview["items"][2]["bindings"][-1]["valueType"] == "integer"
            assert preview["items"][1]["extractRules"][0]["sourceExpr"] == "/metadata/0/id"
        body = {**values, "requestId": str(uuid4()), "name": scenario}
        imported = config_data(
            config_command(ready, "post", "/scenario-collection/import", **body), 200
        )
        replay = config_data(
            config_command(ready, "post", "/scenario-collection/import", **body), 200
        )
        assert replay == {**imported, "replayed": True}
        run_url = f"/v1/api-collections/{imported['collectionId']}/run"
        kicked = ready.api.post(run_url, headers=ready.headers, json={"environmentId": env})
        if scenario == "missing":
            assert config_data(kicked, 400)["reason"] == "scenario_inputs_missing_or_invalid"
            continue
        config_data(kicked, 200)
        for path in ("claim", "claim-next"):
            assert (
                ready.api.post(
                    f"/internal/api-worker/tasks/{path}",
                    headers=ready.worker_headers,
                    json={"workerId": "old-worker"},
                ).status_code
                == 204
            )
        claim = config_data(
            ready.api.post(
                "/internal/api-worker/tasks/claim-next",
                headers=ready.worker_headers,
                json={"workerId": "scenario-worker", "capabilities": [version]},
            ),
            200,
        )
        snapshot = config_data(
            ready.api.get(
                f"/internal/api-worker/tasks/{claim['taskId']}/snapshot",
                headers=ready.worker_headers,
            ),
            200,
        )["collectionRun"]
        assert len(snapshot["items"]) == len(preview["items"])
        assert all(not item["continueOnFailure"] for item in snapshot["items"])
        assert snapshot["items"][-1]["caseRun"]["requestTemplate"]["scenarioStepId"] in {
            "detail",
            "slice",
        }
        (tmp_path / f"{scenario}.json").write_text(json.dumps(snapshot))


@pytest.mark.parametrize("api_match_ready", ["state_relation"], indirect=True)
@pytest.mark.parametrize("long_data_first", [False, True], ids=["state-first", "long-data-first"])
def test_unified_match_projects_state_independently_from_data(dfmr_candidate, long_data_first):
    ready, _ = dfmr_candidate
    ready.match_url = ready.config_path

    def state_and_data(output):
        output["evidence"][0]["quote"] = "仅在 READY 状态时使用 ID 启动切片"
        scenario = output["scenarios"][0]
        scenario["actions"] = [
            {
                "actionId": "check",
                "order": 1,
                "verb": "查询",
                "object": "采集数据",
                "required": True,
                "sourceBlockIds": ["B1"],
                "stateTransition": {"to": "READY", "evidenceIds": ["ev"]},
            },
            {
                "actionId": "slice",
                "order": 2,
                "verb": "启动",
                "object": "切片",
                "required": True,
                "sourceBlockIds": ["B1"],
            },
        ]
        scenario["dependencies"] = [
            {
                "fromActionId": "check",
                "toActionId": "slice",
                "kind": kind,
                "binding": binding,
                "sourceBlockIds": ["B1"],
            }
            for kind, binding in (
                ("state", {"fromPointer": "/metadata/status"}),
                ("data", {"fromPointer": "/metadata/id", "toPointer": "/path/dataId"}),
            )
        ]
        if long_data_first:
            scenario["dependencies"].reverse()
            scenario["dependencies"][0]["binding"]["fromPointer"] = "/metadata/" + "x" * 513
        output["actionMatches"] = [
            {
                "actionId": step,
                "assessments": [
                    {
                        "candidateRef": {"interfaceId": step, "recordVersion": 1},
                        "fit": "semantic",
                        "evidenceIds": ["ev"],
                        "differences": [
                            {"dimension": "business_identity", "judgment": "supports", "note": note}
                        ],
                    }
                ],
            }
            for step, note in (("check", "查询采集数据"), ("slice", "启动切片"))
        ]

    attempt, _ = simulated_match(
        ready, unified=True, start_path="/candidate-run", edit=state_and_data
    )
    assert attempt["status"] == "succeeded"
    view = read(ready, ready.config_path + "/candidates/" + attempt["candidateId"])[
        "interfaceConfig"
    ]
    dependencies = view["graph"]["scenarios"][0]["dependencies"]
    state, data = reversed(dependencies) if long_data_first else dependencies
    assert state["kind"] == "state"
    assert state["condition"] == {"pointer": "/metadata/status", "equals": "READY"}
    assert data["kind"] == "data"
    if long_data_first:
        assert data["binding"] is None
        assert any(
            gap["code"] == "missing_binding" for gap in view["validation"]["scenarios"][0]["gaps"]
        )
    else:
        assert data["binding"] == {
            "fromPointer": "/metadata/id",
            "toPointer": "/path/dataId",
        }
        assert [
            (gap["code"], gap["stepId"], gap["field"])
            for gap in view["validation"]["scenarios"][0]["gaps"]
        ] == [("missing_input", "check", "/path/dataId")]


def test_unified_config_reads_match_report_and_recomputes_after_removal(dfmr_candidate):
    ready, _ = dfmr_candidate
    ready.match_url = ready.config_path
    attempt, _ = simulated_match(ready, unified=True, start_path="/candidate-run")
    assert attempt["status"] == "succeeded"
    path = ready.config_path + "/candidates/" + attempt["candidateId"]
    candidate = read(ready, path)
    assert "matchEvidence" not in candidate["interfaceConfig"]["items"][0]
    report = candidate["interfaceConfig"]["matchReport"]
    action = report["actions"][0]
    assert (action["scenarioId"], action["order"], action["verb"], action["object"]) == (
        "order",
        1,
        "创建",
        "订单",
    )
    assert action["required"] is True
    assert action["material"] and action["material"][0]["locator"]
    assert action["material"][0]["quote"] == "POST /orders"
    assert [entry["interfaceId"] for entry in action["coverage"]] == ["orders-create"]
    assert action["coverage"][0]["fit"] == "direct"
    assert action["coverage"][0]["quotes"][0]["quote"] == "POST /orders"
    assert "reasonCode" not in action
    graph = candidate["interfaceConfig"]["graph"]
    inferred = graph["scenarios"][0]["steps"][0]
    assert inferred["source"] == "automatic"
    assert inferred["evidenceRefs"][-1].startswith("interface:orders-create:")
    assert any(reference.startswith("material:") for reference in inferred["evidenceRefs"])
    tampered = deepcopy(graph)
    tampered["scenarios"][0]["steps"][0]["evidenceRefs"].append("material:other:forged")
    assert (
        config_data(
            config_command(
                ready,
                "patch",
                "/candidates/" + candidate["candidateId"],
                requestId=str(uuid4()),
                **config_edit_version(candidate),
                graph=tampered,
            ),
            400,
        )["reason"]
        == "invalid_graph_provenance"
    )

    config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, candidate)), 200
    )
    current = read(ready, ready.config_path + "/current")
    assert current["interfaceConfig"]["matchReport"] == report

    derived = config_data(
        config_command(
            ready,
            "post",
            f"/candidates/{candidate['candidateId']}/derive",
            requestId=str(uuid4()),
            **config_edit_version(candidate),
            removeInterfaceIds=["orders-create"],
        ),
        200,
    )
    removed = read(ready, ready.config_path + "/candidates/" + derived["candidateId"])
    removed_action = removed["interfaceConfig"]["matchReport"]["actions"][0]
    assert removed_action["coverage"] == []
    assert removed_action["reasonCode"] == "excluded"
    assert removed_action["reasonDetail"] == (
        "命中的接口已从配置中移除，可在图上「＋添加接口」补回后重新覆盖该动作。"
    )
    ready.legacy_match_snapshot = False
    ready.transition_match_snapshot = True
    capture, old_snapshot = simulated_match(
        ready,
        unified=True,
        start_path="/candidate-run",
        start_data={"base": {"kind": "current", "expectedCurrentToken": current["currentToken"]}},
    )
    assert old_snapshot["matchMode"] == "interface_capture"
    assert old_snapshot["skillName"] == "mtx-match-api-interfaces"
    captured = config_saved(ready, capture)["interfaceConfig"]
    assert captured["graph"] == graph
    assert "matchReport" not in captured
    assert captured["items"][0]["matchReason"] == "需求材料明确引用此接口"
    assert read(ready, path)["interfaceConfig"] == candidate["interfaceConfig"]


def test_manual_config_has_no_match_report(dfmr_candidate):
    ready, identifiers = dfmr_candidate
    create = {"requestId": str(uuid4()), "interfaceIds": identifiers}
    candidate = config_view(ready, config_command(ready, "post", "/candidates", **create), 201)
    assert "matchReport" not in candidate["interfaceConfig"]


def matched_two_step_data(output, target, from_pointer, to_pointer, *, verification_mode=None):
    scenario = output["scenarios"][0]
    scenario["actions"][0]["references"] = []
    action = {
        "actionId": "target",
        "order": 2,
        "verb": "执行",
        "object": target,
        "required": True,
        "sourceBlockIds": ["B1"],
    }
    if verification_mode:
        action["preconditions"] = [
            {
                "constraintId": "ready-required",
                "text": "采集记录必须达到 READY 才能切片"
                if verification_mode == "runtime_state"
                else "测试样本已获批准",
                "basisStatus": "explicit",
                "sourceBlockIds": ["B1"],
                "verificationMode": verification_mode,
            }
        ]
    scenario["actions"].append(action)
    assessment = output["actionMatches"][0]["assessments"][0]
    assessment.update(
        fit="semantic",
        differences=[
            {"dimension": "business_identity", "judgment": "supports", "note": "匹配动作"}
        ],
    )
    output["actionMatches"].append(
        {
            "actionId": "target",
            "assessments": [
                {
                    **assessment,
                    "candidateRef": {"interfaceId": target, "recordVersion": 1},
                }
            ],
        }
    )
    scenario["dependencies"] = [
        {
            "fromActionId": "create",
            "toActionId": "target",
            "kind": "data",
            "sourceBlockIds": ["B1"],
            "binding": {"fromPointer": from_pointer, "toPointer": to_pointer},
        }
    ]


def test_unified_match_keeps_ambiguous_data_provider_unresolved(dfmr_candidate):
    ready, _ = dfmr_candidate
    ready.match_url = ready.config_path

    async def add_alternative(session):
        create = await session.scalar(
            sa.select(ApiInterface).where(ApiInterface.interface_id == "create")
        )
        session.add(
            ApiInterface(
                interface_id="create-alternative",
                software_repository_id=create.software_repository_id,
                name="另一任务创建接口",
                method="POST",
                path="/alternative/tasks",
                path_key=path_key("/alternative/tasks"),
                response_schema_json=create.response_schema_json,
            )
        )
        await session.commit()

    run_in_app(ready, add_alternative)

    def propose_both(output):
        matched_two_step_data(output, "detail", "/metadata/id", "/path/id")
        assessments = output["actionMatches"][0]["assessments"]
        assessments.append(
            {
                **assessments[0],
                "candidateRef": {"interfaceId": "create-alternative", "recordVersion": 1},
            }
        )

    attempt, _ = simulated_match(
        ready, interface_id="create", unified=True, start_path="/candidate-run", edit=propose_both
    )
    assert attempt["status"] == "succeeded"
    config = read(ready, ready.config_path + "/candidates/" + attempt["candidateId"])[
        "interfaceConfig"
    ]
    assert config["graph"]["scenarios"][0]["dependencies"] == []
    validation = config["validation"]["scenarios"][0]
    assert validation["status"] == "incomplete"
    assert validation["executionOrder"] == []
    assert ("ambiguous_interface", "create") in {
        (gap["code"], gap["stepId"]) for gap in validation["gaps"]
    }


@pytest.mark.parametrize(
    ("target", "from_pointer", "to_pointer", "expected"),
    [
        ("detail", "/metadata/id", "/path/id", "string"),
        ("collect", "/metadata/status", "/body/jobId", None),
    ],
)
def test_unified_automatic_bindings_share_compiler_types(
    dfmr_candidate, target, from_pointer, to_pointer, expected
):
    ready, _ = dfmr_candidate
    ready.match_url = ready.config_path
    attempt, _ = simulated_match(
        ready,
        interface_id="create",
        unified=True,
        start_path="/candidate-run",
        edit=lambda output: matched_two_step_data(output, target, from_pointer, to_pointer),
    )
    path = "/candidates/" + attempt["candidateId"]
    candidate = read(ready, ready.config_path + path)
    graph = candidate["interfaceConfig"]["graph"]
    if expected:
        assert graph["scenarios"][0]["dependencies"][0]["binding"] == {
            "fromPointer": from_pointer,
            "toPointer": to_pointer,
        }
        assert candidate["interfaceConfig"]["validation"]["scenarios"][0]["status"] == "ready"
        adopted = config_data(
            config_command(ready, "post", "/adoption", **config_review_body(ready, candidate)), 200
        )
        preview = config_data(
            config_command(
                ready,
                "post",
                "/scenario-collection/preview",
                candidateId=candidate["candidateId"],
                contentToken=adopted["contentToken"],
                scenarioId="order",
            ),
            200,
        )
        assert preview["items"][1]["bindings"][0]["valueType"] == expected
    else:
        edge = graph["scenarios"][0]["dependencies"][0]
        assert edge["binding"] is None
        edge.update(
            source="manual",
            evidenceRefs=[],
            binding={
                "fromPointer": from_pointer,
                "toPointer": to_pointer,
            },
        )
        rejected = config_data(
            config_command(
                ready,
                "patch",
                path,
                requestId=str(uuid4()),
                graph=graph,
                **config_edit_version(candidate),
            ),
            400,
        )
        assert "incompatible_binding" in {
            gap["code"] for gap in rejected["validation"]["scenarios"][0]["gaps"]
        }


@pytest.mark.parametrize("proof", ["condition", "review"])
def test_unified_matched_readiness_requires_scoped_proof(dfmr_candidate, proof):
    ready, _ = dfmr_candidate
    ready.match_url = ready.config_path
    attempt, _ = simulated_match(
        ready,
        interface_id="create",
        unified=True,
        start_path="/candidate-run",
        edit=lambda output: matched_two_step_data(
            output,
            "slice",
            "/metadata/id",
            "/path/dataId",
            verification_mode="external_fact" if proof == "review" else "runtime_state",
        ),
    )
    path = "/candidates/" + attempt["candidateId"]
    candidate = read(ready, ready.config_path + path)

    def check_status(value, expected):
        validation = value["interfaceConfig"]["validation"]["scenarios"][0]
        assert validation["status"] == expected
        if expected == "incomplete":
            assert any(
                gap.get("constraintId") == "ready-required" and gap["stepId"] == "target"
                for gap in validation["gaps"]
            )

    check_status(candidate, "incomplete")
    graph = candidate["interfaceConfig"]["graph"]
    step = graph["scenarios"][0]["steps"][-1]
    step["position"] = {"x": 20, "y": 40}
    graph["scenarios"][0]["dependencies"].append(
        {
            "dependencyId": "order-only",
            "fromStepId": "create",
            "toStepId": "target",
            "kind": "sequence",
        }
    )
    candidate = config_view(
        ready,
        config_command(
            ready,
            "patch",
            path,
            requestId=str(uuid4()),
            graph=graph,
            **config_edit_version(candidate),
        ),
        200,
    )
    check_status(candidate, "incomplete")

    graph["scenarios"][0]["businessReviews"] = [
        {
            "stepId": "create" if proof == "review" else "target",
            "constraintId": "ready-required",
            "definitionDigest": step["definitionDigest"],
            "note": "已人工复核",
        }
    ]
    rejected = config_data(
        config_command(
            ready,
            "patch",
            path,
            requestId=str(uuid4()),
            graph=graph,
            **config_edit_version(candidate),
        ),
        400,
    )
    assert "invalid_business_review" in {
        gap["code"] for gap in rejected["validation"]["scenarios"][0]["gaps"]
    }
    check_status(read(ready, ready.config_path + path), "incomplete")
    if proof == "condition":
        graph["scenarios"][0]["businessReviews"].clear()
        graph["scenarios"][0]["dependencies"].append(
            {
                "dependencyId": "checked-state",
                "fromStepId": "create",
                "toStepId": "target",
                "kind": "state",
                "condition": {
                    "pointer": "/metadata/status",
                    "equals": "READY",
                    "constraintId": "ready-required",
                },
            }
        )
    else:
        graph["scenarios"][0]["businessReviews"][0]["stepId"] = "target"
    candidate = config_view(
        ready,
        config_command(
            ready,
            "patch",
            path,
            requestId=str(uuid4()),
            graph=graph,
            **config_edit_version(candidate),
        ),
        200,
    )
    check_status(candidate, "ready")

    if proof == "condition":
        graph["scenarios"][0]["dependencies"].pop()
    else:
        graph["scenarios"][0]["businessReviews"].clear()
    candidate = config_view(
        ready,
        config_command(
            ready,
            "patch",
            path,
            requestId=str(uuid4()),
            graph=graph,
            **config_edit_version(candidate),
        ),
        200,
    )
    check_status(candidate, "incomplete")


@pytest.mark.parametrize("scope", ["constraint", "step", "scenario"])
def test_unified_state_proof_only_resolves_its_exact_match_gap(dfmr_candidate, scope):
    ready, _ = dfmr_candidate
    ready.match_url = ready.config_path
    step_id = None if scope == "scenario" else "target"
    ready_gap = ("target", "ready-required", "采集记录必须达到 READY 才能切片")
    upload_gap = (step_id, "upload-required" if scope == "constraint" else None, "作业须上传样本")
    independent_gaps = {upload_gap}
    if scope == "step":
        independent_gaps.add((step_id, None, "样本须完成同步"))

    def report_gaps(output):
        matched_two_step_data(
            output, "slice", "/metadata/id", "/path/dataId", verification_mode="runtime_state"
        )
        scenario = output["scenarios"][0]
        if scope == "constraint":
            scenario["actions"][-1]["preconditions"].append(
                {
                    "constraintId": upload_gap[1],
                    "text": upload_gap[2],
                    "basisStatus": "explicit",
                    "sourceBlockIds": ["B1"],
                }
            )
        else:
            scenario["unresolved"] = [
                {
                    "scenarioId": "order",
                    "code": "missing_state_condition",
                    "detail": detail,
                    **({"actionId": owner} if owner else {}),
                }
                for owner, _, detail in sorted(independent_gaps)
            ]

    attempt, _ = simulated_match(
        ready, interface_id="create", unified=True, start_path="/candidate-run", edit=report_gaps
    )
    path = "/candidates/" + attempt["candidateId"]
    candidate = read(ready, ready.config_path + path)
    graph = candidate["interfaceConfig"]["graph"]
    scenario = graph["scenarios"][0]

    def assert_validation(item, expected):
        validation = item["interfaceConfig"]["validation"]["scenarios"][0]
        assert validation["status"] == ("incomplete" if expected else "ready")
        assert validation["executionOrder"] == ([] if expected else ["create", "target"])
        assert {
            (gap["stepId"], gap.get("constraintId"), gap["detail"]) for gap in validation["gaps"]
        } == expected

    def patch(item):
        return config_view(
            ready,
            config_command(
                ready,
                "patch",
                path,
                requestId=str(uuid4()),
                graph=graph,
                **config_edit_version(item),
            ),
            200,
        )

    def state_edge(name, pointer, value, constraint):
        return {
            "dependencyId": name,
            "fromStepId": "create",
            "toStepId": "target",
            "kind": "state",
            "condition": {
                "pointer": pointer,
                "equals": value,
                **({"constraintId": constraint} if constraint else {}),
            },
        }

    def adopt_and_build(item, status):
        adopted = config_data(
            config_command(ready, "post", "/adoption", **config_review_body(ready, item)), 200
        )
        source = {
            "candidateId": adopted["candidateId"],
            "contentToken": adopted["contentToken"],
            "scenarioId": "order",
        }
        preview = config_data(
            config_command(ready, "post", "/scenario-collection/preview", **source), status
        )
        imported = config_data(
            config_command(
                ready,
                "post",
                "/scenario-collection/import",
                name="exact state proof",
                requestId=str(uuid4()),
                **source,
            ),
            status,
        )
        if status == 409:
            assert preview["reason"] == imported["reason"] == "scenario_incomplete"
        return preview, imported

    assert_validation(candidate, independent_gaps | {ready_gap})
    scenario["dependencies"].append(
        state_edge("prove-ready", "/metadata/status", "READY", "ready-required")
    )
    candidate = patch(candidate)
    assert_validation(candidate, independent_gaps)

    assertion = scenario["dependencies"].pop()
    candidate = patch(candidate)
    assert_validation(candidate, independent_gaps | {ready_gap})
    scenario["dependencies"].append(assertion)
    if scope != "constraint":
        scenario["dependencies"].append(
            state_edge("unlinked-upload", "/metadata/uploaded", True, None)
        )
    candidate = patch(candidate)
    assert_validation(candidate, independent_gaps)
    if scope == "scenario":
        graph["scenarios"].clear()
        candidate = patch(candidate)
        for entry in [*scenario["steps"], *scenario["dependencies"]]:
            entry.update(source="manual", evidenceRefs=[])
        graph["scenarios"].append(scenario)
        candidate = patch(candidate)
        assert_validation(candidate, independent_gaps)
    adopt_and_build(candidate, 409)

    if scope == "constraint":
        scenario["dependencies"].append(
            state_edge("prove-upload", "/metadata/uploaded", True, "upload-required")
        )
        derived = config_data(
            config_command(
                ready,
                "post",
                path + "/derive",
                requestId=str(uuid4()),
                graph=graph,
                **config_edit_version(candidate),
            ),
            200,
        )
        updated = read(ready, ready.config_path + "/candidates/" + derived["candidateId"])
        assert_validation(updated, set())
        preview, imported = adopt_and_build(updated, 200)
        assert [
            (rule["targetExpr"], rule["expectedValue"])
            for rule in preview["items"][0]["assertRules"]
            if rule["comparator"] == "json_eq"
        ] == [("/metadata/status", "READY"), ("/metadata/uploaded", True)]
        assert imported["importedCaseCount"] == 2


@pytest.mark.parametrize("linked", [False, True], ids=["anonymous", "scoped"])
def test_unified_rematch_after_removal_preserves_scoped_state_gap(dfmr_candidate, linked):
    ready, _ = dfmr_candidate
    ready.match_url = ready.config_path
    upload_gap = {
        "scenarioId": "order",
        "actionId": "target",
        "code": "missing_state_condition",
        "detail": "核对作业已上传采集样本",
    }
    if linked:
        upload_gap["constraintId"] = "upload-required"

    def match(base=None):
        def result(output):
            matched_two_step_data(
                output,
                "slice",
                "/metadata/id",
                "/path/dataId",
                verification_mode="runtime_state" if base is None else None,
            )
            scenario = output["scenarios"][0]
            if base is None:
                scenario["unresolved"] = [upload_gap]
                if linked:
                    scenario["actions"][-1]["preconditions"].append(
                        {
                            "constraintId": "upload-required",
                            "text": upload_gap["detail"],
                            "basisStatus": "explicit",
                            "sourceBlockIds": ["B1"],
                        }
                    )
            else:
                output["scenarios"].append(
                    {
                        "scenarioId": "new-order",
                        "title": "新增场景",
                        "sourceBlockIds": ["B1"],
                        "actions": [{**scenario["actions"][0], "actionId": "new-create"}],
                    }
                )
                output["actionMatches"].append(
                    {**output["actionMatches"][0], "actionId": "new-create"}
                )

        attempt, _ = simulated_match(
            ready,
            interface_id="create",
            unified=True,
            start_path="/candidate-run",
            edit=result,
            start_data={"base": base} if base is not None else None,
        )
        assert attempt["status"] == "succeeded"
        return read(ready, ready.config_path + "/candidates/" + attempt["candidateId"])

    first = match()
    graph = first["interfaceConfig"]["graph"]
    [original] = graph["scenarios"]

    def save(item, value):
        return config_view(
            ready,
            config_command(
                ready,
                "patch",
                "/candidates/" + item["candidateId"],
                requestId=str(uuid4()),
                graph=value,
                **config_edit_version(item),
            ),
            200,
        )

    empty = save(first, {**graph, "scenarios": []})
    rematched = match(
        {"kind": "candidate", "candidateId": empty["candidateId"], **config_edit_version(empty)}
    )
    graph = rematched["interfaceConfig"]["graph"]
    assert graph["scenarios"][0]["steps"] == []
    for record in [*original["steps"], *original["dependencies"]]:
        record.update(source="manual", evidenceRefs=[])
    graph["scenarios"][0] = original
    candidate = save(rematched, graph)

    def validation(item, scenario_id):
        return next(
            row
            for row in item["interfaceConfig"]["validation"]["scenarios"]
            if row["scenarioId"] == scenario_id
        )

    assert validation(candidate, "new-order")["status"] == "ready"
    assert validation(candidate, "order")["status"] == "incomplete"
    original["dependencies"].append(
        {
            "dependencyId": "ready-proof",
            "fromStepId": "create",
            "toStepId": "target",
            "kind": "state",
            "condition": {
                "pointer": "/metadata/status",
                "equals": "READY",
                "constraintId": "ready-required",
            },
        }
    )
    candidate = save(candidate, graph)
    remaining = validation(candidate, "order")
    assert remaining["status"] == "incomplete"
    assert remaining["executionOrder"] == []
    assert {
        (gap["stepId"], gap.get("constraintId"), gap["detail"]) for gap in remaining["gaps"]
    } == {
        ("target", upload_gap.get("constraintId"), upload_gap["detail"]),
    }

    def adopt_and_build(item, expected):
        adoption = config_data(
            config_command(ready, "post", "/adoption", **config_review_body(ready, item)), 200
        )
        source = {
            "candidateId": adoption["candidateId"],
            "contentToken": adoption["contentToken"],
            "scenarioId": "order",
        }
        preview = config_data(
            config_command(ready, "post", "/scenario-collection/preview", **source), expected
        )
        imported = config_data(
            config_command(
                ready,
                "post",
                "/scenario-collection/import",
                **source,
                requestId=str(uuid4()),
                name="restored original scope",
            ),
            expected,
        )
        return preview, imported

    preview, imported = adopt_and_build(candidate, 409)
    assert preview["reason"] == imported["reason"] == "scenario_incomplete"
    if linked:
        original["dependencies"].append(
            {
                "dependencyId": "upload-proof",
                "fromStepId": "create",
                "toStepId": "target",
                "kind": "state",
                "condition": {
                    "pointer": "/metadata/uploaded",
                    "equals": True,
                    "constraintId": "upload-required",
                },
            }
        )
        derived = config_data(
            config_command(
                ready,
                "post",
                "/candidates/" + candidate["candidateId"] + "/derive",
                requestId=str(uuid4()),
                graph=graph,
                **config_edit_version(candidate),
            ),
            200,
        )
        repaired = read(ready, ready.config_path + "/candidates/" + derived["candidateId"])
        assert validation(repaired, "order")["status"] == "ready"
        preview, imported = adopt_and_build(repaired, 200)
        assert imported["importedCaseCount"] == 2
        assert [
            (rule["targetExpr"], rule["expectedValue"])
            for rule in preview["items"][0]["assertRules"]
            if rule["comparator"] == "json_eq"
        ] == [("/metadata/status", "READY"), ("/metadata/uploaded", True)]


@pytest.mark.parametrize(
    ("first_mode", "next_mode", "other_scope", "api"),
    [
        ("runtime_state", "external_fact", "step", "sqlite"),
        ("external_fact", "runtime_state", "scenario", "sqlite"),
        (None, "external_fact", "scenario", "sqlite"),
        pytest.param(
            "external_fact", "runtime_state", "scenario", "mysql", marks=pytest.mark.mysql
        ),
    ],
    indirect=["api"],
)
def test_unified_rematch_preserves_strict_state_proof(
    dfmr_candidate, first_mode, next_mode, other_scope
):
    ready, _ = dfmr_candidate
    ready.match_url = ready.config_path
    constraint = "ready-required"

    def rule(mode, detail):
        return {
            "constraintId": constraint,
            "text": detail,
            "basisStatus": "explicit",
            "sourceBlockIds": ["B1"],
            **({"verificationMode": mode} if mode is not None else {}),
        }

    def match(mode, parent=None, *, different_owner=False):
        def result(output):
            matched_two_step_data(output, "slice", "/metadata/id", "/path/dataId")
            order = output["scenarios"][0]
            if not different_owner:
                order["actions"][-1]["preconditions"] = [rule(mode, "采集记录须达到 READY")]
            else:
                fact = rule("external_fact", "本次输入已获得外部批准")
                if other_scope == "step":
                    order["actions"][0]["preconditions"] = [fact]
                else:
                    output["scenarios"].append(
                        {
                            "scenarioId": "audit",
                            "title": "外部审批",
                            "sourceBlockIds": ["B1"],
                            "actions": [
                                {
                                    **order["actions"][0],
                                    "actionId": "audit-create",
                                    "preconditions": [fact],
                                }
                            ],
                        }
                    )
                    output["actionMatches"].append(
                        {**output["actionMatches"][0], "actionId": "audit-create"}
                    )

        base = None
        if parent is not None:
            base = {
                "base": {
                    "kind": "candidate",
                    "candidateId": parent["candidateId"],
                    **config_edit_version(parent),
                }
            }
        attempt, _ = simulated_match(
            ready,
            interface_id="create",
            unified=True,
            start_path="/candidate-run",
            edit=result,
            start_data=base,
        )
        assert attempt["status"] == "succeeded"
        return read(ready, ready.config_path + "/candidates/" + attempt["candidateId"])

    def save(item, graph, expected=200):
        return config_data(
            config_command(
                ready,
                "patch",
                "/candidates/" + item["candidateId"],
                requestId=str(uuid4()),
                graph=graph,
                **config_edit_version(item),
            ),
            expected,
        )

    first = match(first_mode)
    graph = first["interfaceConfig"]["graph"]
    [original] = graph["scenarios"]
    removed = config_saved(ready, save(first, {**graph, "scenarios": []}))
    rematched = match(next_mode, removed)
    for record in [*original["steps"], *original["dependencies"]]:
        record.update(source="manual", evidenceRefs=[])
    restored = config_saved(ready, save(rematched, graph))
    current = match(None, restored, different_owner=True)
    graph = current["interfaceConfig"]["graph"]
    order = graph["scenarios"][0]
    [requirement] = [
        gap
        for gap in current["interfaceConfig"]["validation"]["scenarios"][0]["gaps"]
        if gap["stepId"] == "target" and gap.get("constraintId") == constraint
    ]
    assert requirement["verificationMode"] == "runtime_state"

    def review(step):
        return {
            "stepId": step["stepId"],
            "constraintId": constraint,
            "definitionDigest": step["definitionDigest"],
            "note": "已人工复核",
        }

    order["businessReviews"] = [review(order["steps"][-1])]
    rejected = save(current, graph, 400)
    assert "invalid_business_review" in {
        gap["code"] for gap in rejected["validation"]["scenarios"][0]["gaps"]
    }
    order["businessReviews"].clear()
    external = order if other_scope == "step" else graph["scenarios"][1]
    external["businessReviews"] = [review(external["steps"][0])]
    reviewed = config_saved(ready, save(current, graph))
    assert [
        (row["scenarioId"], [gap["stepId"] for gap in row["gaps"]])
        for row in reviewed["interfaceConfig"]["validation"]["scenarios"]
    ] == [("order", ["target"])] + ([("audit", [])] if other_scope == "scenario" else [])

    def adopt(item):
        adopted = config_data(
            config_command(ready, "post", "/adoption", **config_review_body(ready, item)), 200
        )
        return {"candidateId": adopted["candidateId"], "contentToken": adopted["contentToken"]}

    def build(source, expected, scenario="order"):
        payload = {**source, "scenarioId": scenario}
        preview = config_data(
            config_command(ready, "post", "/scenario-collection/preview", **payload), expected
        )
        imported = config_data(
            config_command(
                ready,
                "post",
                "/scenario-collection/import",
                **payload,
                requestId=str(uuid4()),
                name=f"Proof {uuid4()}",
            ),
            expected,
        )
        if expected == 409:
            assert preview["reason"] == imported["reason"] == "scenario_incomplete"
        return preview

    historic = adopt(reviewed)
    build(historic, 409)
    if other_scope == "scenario":
        build(historic, 200, "audit")
    order["dependencies"].append(
        {
            "dependencyId": "ready-proof",
            "fromStepId": "create",
            "toStepId": "target",
            "kind": "state",
            "condition": {
                "pointer": "/metadata/status",
                "equals": "READY",
                "constraintId": constraint,
            },
        }
    )
    derived = config_data(
        config_command(
            ready,
            "post",
            "/candidates/" + reviewed["candidateId"] + "/derive",
            requestId=str(uuid4()),
            graph=graph,
            **config_edit_version(reviewed),
        ),
        200,
    )
    repaired = read(ready, ready.config_path + "/candidates/" + derived["candidateId"])
    preview = build(adopt(repaired), 200)
    assert [
        (rule["targetExpr"], rule["expectedValue"])
        for rule in preview["items"][0]["assertRules"]
        if rule["comparator"] == "json_eq"
    ] == [("/metadata/status", "READY")]
    build(historic, 409)


@pytest.mark.parametrize(
    "duplicate", [False, True], ids=["unknown-gap-mode", "duplicate-declaration"]
)
def test_unified_same_match_cannot_relax_state_proof(dfmr_candidate, duplicate):
    ready, _ = dfmr_candidate
    ready.match_url = ready.config_path

    def result(output):
        matched_two_step_data(
            output, "slice", "/metadata/id", "/path/dataId", verification_mode="external_fact"
        )
        scenario = output["scenarios"][0]
        rules = scenario["actions"][-1]["preconditions"]
        if duplicate:
            rules.insert(0, {**rules[0], "verificationMode": "runtime_state"})
        else:
            scenario["unresolved"] = [
                {
                    "scenarioId": "order",
                    "actionId": "target",
                    "constraintId": "ready-required",
                    "code": "unverified_business_precondition",
                    "detail": "前置条件待核验",
                }
            ]

    attempt, _ = simulated_match(
        ready, interface_id="create", unified=True, start_path="/candidate-run", edit=result
    )
    if duplicate:
        assert attempt["status"] == "failed" and attempt["candidateId"] is None
        return
    candidate = read(ready, ready.config_path + "/candidates/" + attempt["candidateId"])
    [gap] = candidate["interfaceConfig"]["validation"]["scenarios"][0]["gaps"]
    assert gap["verificationMode"] == "runtime_state"


@pytest.mark.parametrize(
    ("linked", "hidden", "api"),
    [
        (False, False, "sqlite"),
        (True, False, "sqlite"),
        (False, True, "sqlite"),
        pytest.param(True, False, "mysql", marks=pytest.mark.mysql),
    ],
    indirect=["api"],
)
def test_unified_runtime_inference_preserves_required_proof(dfmr_candidate, linked, hidden):
    ready, _ = dfmr_candidate
    ready.match_url = ready.config_path

    def match(mode, parent=None):
        def result(output):
            matched_two_step_data(
                output, "slice", "/metadata/id", "/path/dataId", verification_mode=mode
            )
            if mode != "runtime_state":
                return
            scenario = output["scenarios"][0]
            scenario["actions"][-1]["preconditions"][0].update(basisStatus="inferred")
            if linked:
                scenario["dependencies"].append(
                    {
                        "fromActionId": "create",
                        "toActionId": "target",
                        "kind": "state",
                        "constraintId": "ready-required",
                        "sourceBlockIds": ["B1"],
                    }
                )

        base = (
            None
            if parent is None
            else {
                "base": {
                    "kind": "candidate",
                    "candidateId": parent["candidateId"],
                    **config_edit_version(parent),
                }
            }
        )
        attempt, _ = simulated_match(
            ready,
            interface_id="create",
            unified=True,
            start_path="/candidate-run",
            edit=result,
            start_data=base,
        )
        assert attempt["status"] == "succeeded"
        return read(ready, ready.config_path + "/candidates/" + attempt["candidateId"])

    def request(candidate, method, suffix, graph, status):
        return config_data(
            config_command(
                ready,
                method,
                "/candidates/" + candidate["candidateId"] + suffix,
                requestId=str(uuid4()),
                graph=graph,
                **config_edit_version(candidate),
            ),
            status,
        )

    def validate_gap(candidate, has_unfilled_edge):
        [validation] = candidate["interfaceConfig"]["validation"]["scenarios"]
        assert validation["status"] == "incomplete"
        assert {gap["code"] for gap in validation["gaps"]} == {
            "unverified_business_precondition",
            *(["missing_state_condition"] if has_unfilled_edge else []),
        }
        [precondition] = [
            gap for gap in validation["gaps"] if gap.get("constraintId") == "ready-required"
        ]
        assert (
            precondition["verificationMode"] == "runtime_state"
            and precondition["stepId"] == "target"
        )

    first = match("external_fact")
    if hidden:
        original = first["interfaceConfig"]["graph"]
        first = config_saved(ready, request(first, "patch", "", {**original, "scenarios": []}, 200))
    inferred = match("runtime_state", first)
    if hidden:
        [restored] = original["scenarios"]
        for item in [*restored["steps"], *restored["dependencies"]]:
            item.update(source="manual", evidenceRefs=[])
        inferred = config_saved(ready, request(inferred, "patch", "", original, 200))
    validate_gap(inferred, linked)
    graph = inferred["interfaceConfig"]["graph"]
    [order] = graph["scenarios"]
    if linked:
        order["dependencies"] = [edge for edge in order["dependencies"] if edge["kind"] != "state"]
        inferred = config_saved(ready, request(inferred, "patch", "", graph, 200))
        validate_gap(inferred, False)
    current = match(None, inferred)
    validate_gap(current, False)
    graph = current["interfaceConfig"]["graph"]
    [order] = graph["scenarios"]
    order["businessReviews"] = [
        {
            "stepId": "target",
            "constraintId": "ready-required",
            "definitionDigest": order["steps"][-1]["definitionDigest"],
            "note": "已人工复核",
        }
    ]
    rejected = request(current, "patch", "", graph, 400)
    assert "invalid_business_review" in {
        gap["code"] for gap in rejected["validation"]["scenarios"][0]["gaps"]
    }
    order["businessReviews"].clear()

    def build(candidate, expected):
        adopted = config_data(
            config_command(ready, "post", "/adoption", **config_review_body(ready, candidate)), 200
        )
        payload = {
            "candidateId": adopted["candidateId"],
            "contentToken": adopted["contentToken"],
            "scenarioId": "order",
        }
        preview = config_data(
            config_command(ready, "post", "/scenario-collection/preview", **payload), expected
        )
        imported = config_data(
            config_command(
                ready,
                "post",
                "/scenario-collection/import",
                **payload,
                requestId=str(uuid4()),
                name="Inferred runtime proof",
            ),
            expected,
        )
        if expected == 409:
            assert preview["reason"] == imported["reason"] == "scenario_incomplete"
        return preview, imported

    build(current, 409)
    order["dependencies"].append(
        {
            "dependencyId": "verify-ready",
            "fromStepId": "create",
            "toStepId": "target",
            "kind": "state",
            "condition": {
                "pointer": "/metadata/status",
                "equals": "READY",
                "constraintId": "ready-required",
            },
        }
    )
    derived = request(current, "post", "/derive", graph, 200)
    complete = read(ready, ready.config_path + "/candidates/" + derived["candidateId"])
    preview, imported = build(complete, 200)
    assert imported["importedCaseCount"] == 2
    assert [
        (rule["targetExpr"], rule["expectedValue"])
        for rule in preview["items"][0]["assertRules"]
        if rule["comparator"] == "json_eq"
    ] == [("/metadata/status", "READY")]


@pytest.mark.parametrize("reverse", [False, True])
def test_unified_match_collects_inferred_state_only_for_related_scopes(dfmr_candidate, reverse):
    ready, _ = dfmr_candidate
    ready.match_url = ready.config_path

    def result(output):
        matched_two_step_data(output, "slice", "/metadata/id", "/path/dataId")
        [order] = output["scenarios"]
        rule_ids = ["edge-scope", "reported-scope", "unrelated"]
        order["actions"][-1]["preconditions"] = [
            {
                "constraintId": key,
                "text": key,
                "basisStatus": "inferred",
                "verificationMode": "external_fact" if key == "edge-scope" else "runtime_state",
                "sourceBlockIds": ["B1"],
            }
            for key in (reversed(rule_ids) if reverse else rule_ids)
        ]
        order["dependencies"].append(
            {
                "fromActionId": "create",
                "toActionId": "target",
                "kind": "state",
                "constraintId": "edge-scope",
                "sourceBlockIds": ["B1"],
            }
        )
        if reverse:
            order["dependencies"].reverse()
        output["coverageGaps"] = [
            {
                "scenarioId": "order",
                "constraintId": "reported-scope",
                "code": "missing_state_condition",
                "detail": "等待采集就绪",
            }
        ]

    attempt, _ = simulated_match(
        ready, interface_id="create", unified=True, start_path="/candidate-run", edit=result
    )
    candidate = read(ready, ready.config_path + "/candidates/" + attempt["candidateId"])
    [validation] = candidate["interfaceConfig"]["validation"]["scenarios"]
    assert {
        gap["constraintId"]
        for gap in validation["gaps"]
        if gap.get("verificationMode") == "runtime_state"
    } == {
        "edge-scope",
        "reported-scope",
    }
    assert not any(gap.get("constraintId") == "unrelated" for gap in validation["gaps"])


@pytest.mark.parametrize(
    ("cyclic", "api"),
    [(False, "sqlite"), (True, "sqlite"), pytest.param(False, "mysql", marks=pytest.mark.mysql)],
    ids=["recover", "real-cycle", "recover-mysql"],
    indirect=["api"],
)
def test_unified_rematch_reviewed_current_can_replace_stale_review(dfmr_candidate, cyclic):
    ready, _ = dfmr_candidate
    ready.match_url = ready.config_path

    def match(current_token=None):
        def result(output):
            matched_two_step_data(
                output,
                "slice",
                "/metadata/id",
                "/path/dataId",
                verification_mode="external_fact" if current_token is None else "runtime_state",
            )
            [scenario] = output["scenarios"]
            if current_token is not None:
                scenario["actions"][-1]["preconditions"][0].update(basisStatus="inferred")
                if cyclic:
                    # This relation only forms a cycle with the saved data edge.
                    scenario["dependencies"] = [
                        {
                            "fromActionId": "target",
                            "toActionId": "create",
                            "kind": "sequence",
                            "sourceBlockIds": ["B1"],
                        }
                    ]
                return
            output["scenarios"].append(
                {
                    "scenarioId": "audit",
                    "title": "外部审批",
                    "sourceBlockIds": ["B1"],
                    "actions": [
                        {
                            **scenario["actions"][0],
                            "actionId": "audit-create",
                            "preconditions": [
                                {
                                    "constraintId": "approved",
                                    "text": "样本已经外部批准",
                                    "basisStatus": "explicit",
                                    "verificationMode": "external_fact",
                                    "sourceBlockIds": ["B1"],
                                }
                            ],
                        }
                    ],
                }
            )
            output["actionMatches"].append(
                {**output["actionMatches"][0], "actionId": "audit-create"}
            )

        base = (
            None
            if current_token is None
            else {"base": {"kind": "current", "expectedCurrentToken": current_token}}
        )
        attempt, _ = simulated_match(
            ready,
            interface_id="create",
            unified=True,
            start_path="/candidate-run",
            edit=result,
            start_data=base,
        )
        assert attempt["status"] == "succeeded"
        return read(ready, ready.config_path + "/candidates/" + attempt["candidateId"])

    def save(candidate, graph, status=200):
        return config_data(
            config_command(
                ready,
                "patch",
                "/candidates/" + candidate["candidateId"],
                requestId=str(uuid4()),
                graph=graph,
                **config_edit_version(candidate),
            ),
            status,
        )

    def adopt(candidate):
        adoption = config_data(
            config_command(ready, "post", "/adoption", **config_review_body(ready, candidate)), 200
        )
        return {"candidateId": adoption["candidateId"], "contentToken": adoption["contentToken"]}

    def build(source, expected, scenario_id="order"):
        payload = {**source, "scenarioId": scenario_id}
        preview = config_data(
            config_command(ready, "post", "/scenario-collection/preview", **payload), expected
        )
        imported = config_data(
            config_command(
                ready,
                "post",
                "/scenario-collection/import",
                **payload,
                requestId=str(uuid4()),
                name=f"Reviewed current {uuid4()}",
            ),
            expected,
        )
        if expected == 409:
            assert preview["reason"] == imported["reason"] == "scenario_incomplete"
        return preview

    initial = match()
    graph = initial["interfaceConfig"]["graph"]
    for scenario, constraint in zip(
        graph["scenarios"], ["ready-required", "approved"], strict=True
    ):
        step = scenario["steps"][-1]
        scenario["businessReviews"] = [
            {
                "stepId": step["stepId"],
                "constraintId": constraint,
                "definitionDigest": step["definitionDigest"],
                "note": "已人工核验",
            }
        ]
    reviewed = config_saved(ready, save(initial, graph))
    historical = adopt(reviewed)
    build(historical, 200)
    # Adopt one rematch to probe its plans and keep the identical sibling draft editable.
    blocked = match(historical["contentToken"])
    editable = match(historical["contentToken"])
    [order_validation, audit_validation] = editable["interfaceConfig"]["validation"]["scenarios"]
    assert order_validation["status"] == "incomplete"
    assert audit_validation["status"] == "ready"
    assert {gap["code"] for gap in order_validation["gaps"]} == {
        "invalid_business_review",
        "unverified_business_precondition",
        *(["match_conflict"] if cyclic else []),
    }
    [review_gap] = [
        gap for gap in order_validation["gaps"] if gap["code"] == "invalid_business_review"
    ]
    assert (review_gap["stepId"], review_gap["constraintId"]) == ("target", "ready-required")
    still_incomplete = adopt(blocked)
    build(still_incomplete, 409)
    build(still_incomplete, 200, "audit")

    repair = editable["interfaceConfig"]["graph"]
    order, audit = repair["scenarios"]
    assert [edge["kind"] for edge in order["dependencies"]] == ["data"]
    assert audit == graph["scenarios"][1]
    order["dependencies"].append(
        {
            "dependencyId": "ready-proof",
            "fromStepId": "create",
            "toStepId": "target",
            "kind": "state",
            "condition": {
                "pointer": "/metadata/status",
                "equals": "READY",
                "constraintId": "ready-required",
            },
        }
    )
    assert save(editable, repair, 400)["reason"] == "invalid_dependency_graph"
    order["businessReviews"].clear()
    repaired = config_saved(ready, save(editable, repair))
    assert repaired["candidateId"] == editable["candidateId"]
    latest = adopt(repaired)
    preview = build(latest, 409 if cyclic else 200)
    if not cyclic:
        assert any(
            rule["targetExpr"] == "/metadata/status" for rule in preview["items"][0]["assertRules"]
        )
    build(latest, 200, "audit")
    build(historical, 200)


def test_unified_previously_frozen_plan_cannot_skip_unlinked_state_gap(dfmr_candidate):
    ready, ids = dfmr_candidate
    graph = {
        "schemaVersion": "api_dependency_graph/1.0",
        "scenarios": [
            scenario_payload(
                "detail", ["create", "detail"], [("create", "detail", "/metadata/id", "/path/id")]
            ),
        ],
    }
    candidate = config_view(
        ready,
        config_command(
            ready, "post", "/candidates", requestId=str(uuid4()), interfaceIds=ids, graph=graph
        ),
        201,
    )
    adopted = config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, candidate)), 200
    )
    gap = {"code": "missing_state_condition", "stepId": "detail", "detail": "作业须上传样本"}

    async def seed_previous_plan(session):
        row = await session.get(AiGenerationCandidate, candidate["candidateId"])
        selection = json.loads(row.content)
        assert selection["plans"]["detail"]
        selection["unresolved"] = {"detail": [gap]}
        row.content = json.dumps(selection, ensure_ascii=False)
        await session.commit()

    in_session(ready.api.app, seed_previous_plan)
    source = {
        "candidateId": adopted["candidateId"],
        "contentToken": adopted["contentToken"],
        "scenarioId": "detail",
    }
    for operation, extra in (
        ("preview", {}),
        ("import", {"name": "previous frozen plan", "requestId": str(uuid4())}),
    ):
        result = config_data(
            config_command(ready, "post", "/scenario-collection/" + operation, **source, **extra),
            409,
        )
        assert result["reason"] == "scenario_incomplete"
        [validation] = result["validation"]["scenarios"]
        assert validation["status"] == "incomplete"
        assert validation["executionOrder"] == []
        assert validation["gaps"] == [{**gap, "dependencyId": None, "field": None}]


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_unified_concurrent_scenario_import_replays_only_same_request(dfmr_candidate):
    ready, identifiers = dfmr_candidate
    graph = {
        "schemaVersion": "api_dependency_graph/1.0",
        "scenarios": [
            scenario_payload(
                "detail", ["create", "detail"], [("create", "detail", "/metadata/id", "/path/id")]
            ),
        ],
    }
    candidate = config_view(
        ready,
        config_command(
            ready,
            "post",
            "/candidates",
            requestId=str(uuid4()),
            graph=graph,
            interfaceIds=identifiers,
        ),
        201,
    )
    adopted = config_data(
        config_command(
            ready,
            "post",
            "/adoption",
            **config_review_body(ready, candidate),
        ),
        200,
    )
    body = {
        "requestId": str(uuid4()),
        "candidateId": candidate["candidateId"],
        "contentToken": adopted["contentToken"],
        "scenarioId": "detail",
        "name": "concurrent-detail",
    }
    barrier = Barrier(2, timeout=10)

    def post(_):
        barrier.wait()
        return config_data(
            config_command(ready, "post", "/scenario-collection/import", **body), 200
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(post, range(2))
    assert first["collectionId"] == second["collectionId"]
    assert {first["replayed"], second["replayed"]} == {True, False}
    conflict = config_command(
        ready, "post", "/scenario-collection/import", **{**body, "requestId": str(uuid4())}
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == 2302


def scenario_import_source(ready, interface_ids, scenario):
    candidate = config_view(
        ready,
        config_command(
            ready,
            "post",
            "/candidates",
            requestId=str(uuid4()),
            interfaceIds=interface_ids,
            graph={"schemaVersion": "api_dependency_graph/1.0", "scenarios": [scenario]},
        ),
        201,
    )
    adopted = config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, candidate)), 200
    )
    return candidate, {
        "candidateId": adopted["candidateId"],
        "contentToken": adopted["contentToken"],
        "scenarioId": scenario["scenarioId"],
        "requireCurrent": True,
    }


@pytest.mark.parametrize("api", [pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True)
def test_unified_scenario_import_retries_mysql_receipt_gap_deadlock(dfmr_candidate, monkeypatch):
    ready, _ = dfmr_candidate
    _, primary = scenario_import_source(
        ready,
        ["create", "detail"],
        scenario_payload(
            "detail", ["create", "detail"], [("create", "detail", "/metadata/id", "/path/id")]
        ),
    )
    pid = project(ready.api, ready.headers, name="Other scenario import project")
    rid = requirement(ready.api, ready.headers, pid)
    other = SimpleNamespace(
        api=ready.api,
        headers=ready.headers,
        pid=pid,
        rid=rid,
        config_path=f"/v1/requirements/{rid}/generation/api/stages/interface_config",
    )

    async def seed_other_interface(session):
        session.add(
            SoftwareRepository(
                software_repository_id="other-import-repo",
                project_id=pid,
                name="Other import repository",
                created_by_user_id=ready.user["userId"],
            )
        )
        await session.flush()
        session.add(
            ApiInterface(
                interface_id="other-health",
                software_repository_id="other-import-repo",
                name="Health",
                method="GET",
                path="/health",
                path_key=path_key("/health"),
                response_status=200,
            )
        )
        await session.commit()
        return (await session.execute(sa.text("SELECT @@transaction_isolation"))).scalar_one()

    assert run_in_app(ready, seed_other_interface) == "REPEATABLE-READ"
    _, secondary = scenario_import_source(
        other, ["other-health"], scenario_payload("health", ["other-health"], [])
    )
    left, right = sorted(((ready, primary), (other, secondary)), key=lambda item: item[0].rid)
    # Fresh keys at the adjacent requirements' boundary share an InnoDB index gap.
    left_body = {
        **left[1],
        "requestId": "ffffffff-ffff-4fff-bfff-ffffffffffff",
        "name": "Independent",
    }
    right_body = {
        **right[1],
        "requestId": "00000000-0000-4000-8000-000000000000",
        "name": "Independent",
    }
    left_read, right_read, release_left = Event(), Event(), Event()
    resolve = api_scenario_collection.adopted_configuration
    errors = []

    async def pause_left(config, source):
        result = await resolve(config, source)
        if str(source.request_id) == left_body["requestId"]:
            left_read.set()
            assert await asyncio.to_thread(release_left.wait, 10)
        elif str(source.request_id) == right_body["requestId"]:
            right_read.set()
        return result

    def capture(error):
        errors.append(
            (
                error.original_exception.args[0],
                "api_interface_match_receipts" in (error.statement or ""),
            )
        )

    def post(target, body):
        return config_command(target, "post", "/scenario-collection/import", **body)

    engine = ready.api.app.state.test_sessions.kw["bind"].sync_engine
    monkeypatch.setattr(api_scenario_collection, "adopted_configuration", pause_left)
    sa.event.listen(engine, "handle_error", capture)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(post, left[0], left_body)
            try:
                assert left_read.wait(timeout=10)
                second = pool.submit(post, right[0], right_body)
                assert right_read.wait(timeout=10)
                with pytest.raises(TimeoutError):
                    second.result(timeout=0.5)
            finally:
                release_left.set()
            responses = [first.result(timeout=15), second.result(timeout=15)]
    finally:
        sa.event.remove(engine, "handle_error", capture)
    assert errors == [(1213, True)]
    receipts = [config_data(response, 200) for response in responses]
    assert all(not item["replayed"] for item in receipts)
    for (target, _), body, receipt in zip(
        (left, right), (left_body, right_body), receipts, strict=True
    ):
        assert config_data(post(target, body), 200) == {**receipt, "replayed": True}

    async def collections(session):
        return (
            await session.execute(sa.select(ApiCollection.project_id, ApiCollection.collection_id))
        ).all()

    persisted = run_in_app(ready, collections)
    assert len(persisted) == 2
    assert dict(persisted) == {
        left[0].pid: receipts[0]["collectionId"],
        right[0].pid: receipts[1]["collectionId"],
    }


@pytest.mark.parametrize("change", ["revoked", "readopted", "replayed"])
def test_unified_scenario_import_retry_rechecks_source_and_receipt(
    dfmr_candidate, monkeypatch, change
):
    ready, _ = dfmr_candidate
    member_user, member = account(ready.api, "scenario-retry-member")
    config_data(
        ready.api.post(
            f"/v1/projects/{ready.pid}/members",
            headers=ready.headers,
            json={"name": "scenario-retry-member", "role": "member"},
        ),
        200,
    )
    candidate, source = scenario_import_source(
        ready,
        ["create", "detail"],
        scenario_payload(
            "detail", ["create", "detail"], [("create", "detail", "/metadata/id", "/path/id")]
        ),
    )
    body = {**source, "requestId": str(uuid4()), "name": "Retry boundary"}
    authorizations = 0
    rolled_back = []
    retrying, resume = Event(), Event()
    authorize = GenerationApplicationScope.authorize
    record = ApiInterfaceMatch.record_receipt

    async def pause_retry(scope, requirement_id, actor_id):
        nonlocal authorizations
        if scope.action == "write" and actor_id == member_user["userId"]:
            authorizations += 1
            if authorizations == 2:
                retrying.set()
                assert await asyncio.to_thread(resume.wait, 10)
        return await authorize(scope, requirement_id, actor_id)

    def abort_once(match, request, signature, response):
        saved = record(match, request, signature, response)
        if str(request.request_id) == body["requestId"] and not rolled_back:
            rolled_back.append(saved["collectionId"])
            raise OperationalError("receipt INSERT", None, Exception(1213, "deadlock"))
        return saved

    def post():
        return config_command(ready, "post", "/scenario-collection/import", headers=member, **body)

    monkeypatch.setattr(GenerationApplicationScope, "authorize", pause_retry)
    monkeypatch.setattr(ApiInterfaceMatch, "record_receipt", abort_once)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(post)
        try:
            assert retrying.wait(timeout=10)
            if change == "revoked":
                response = ready.api.delete(
                    f"/v1/projects/{ready.pid}/members/{member_user['userId']}",
                    headers=ready.headers,
                )
                assert response.status_code == 200
            elif change == "readopted":
                config_data(
                    config_command(
                        ready, "post", "/adoption", **config_review_body(ready, candidate)
                    ),
                    200,
                )
            else:
                concurrent_receipt = config_data(post(), 200)
                assert not concurrent_receipt["replayed"]
        finally:
            resume.set()
        result = pending.result(timeout=15)

    async def collections(session):
        return (await session.scalars(sa.select(ApiCollection.collection_id))).all()

    persisted = run_in_app(ready, collections)
    assert not set(persisted).intersection(rolled_back)
    if change == "revoked":
        assert result.status_code == 403 and persisted == []
    elif change == "readopted":
        assert config_data(result, 409)["reason"] == "concurrent_change" and persisted == []
    else:
        assert config_data(result, 200) == {**concurrent_receipt, "replayed": True}
        assert persisted == [concurrent_receipt["collectionId"]]


@pytest.mark.parametrize(
    ("code", "disconnected", "attempts"), [(1213, False, 3), (1205, False, 1), (1213, True, 1)]
)
async def test_unified_scenario_import_limits_deadlock_retries(
    monkeypatch, code, disconnected, attempts
):
    failed = AsyncMock(
        side_effect=OperationalError(
            None, None, Exception(code), connection_invalidated=disconnected
        )
    )
    monkeypatch.setattr(api_scenario_collection, "_import_scenario_collection_once", failed)
    with pytest.raises(OperationalError):
        await api_scenario_collection.import_scenario_collection(None, None)
    assert failed.await_count == attempts


def test_unified_unrelated_http_step_preserves_match_state_gap(dfmr_candidate):
    ready, _ = dfmr_candidate
    ready.match_url = ready.config_path

    def report_gap(result):
        result["coverageGaps"] = [
            {
                "scenarioId": "order",
                "actionId": "create",
                "code": "runtime_state_unverified",
                "detail": "未核实创建订单前需通过的授权状态",
            }
        ]

    attempt, _ = simulated_match(ready, unified=True, start_path="/candidate-run", edit=report_gap)
    path = "/candidates/" + attempt["candidateId"]
    candidate = read(ready, ready.config_path + path)
    graph = candidate["interfaceConfig"]["graph"]
    graph["scenarios"][0]["steps"].append({"stepId": "unrelated", "interfaceId": "create"})
    graph["scenarios"][0]["dependencies"].append(
        {
            "dependencyId": "unrelated-sequence",
            "fromStepId": "unrelated",
            "toStepId": "create",
            "kind": "sequence",
        }
    )
    candidate = config_view(
        ready,
        config_command(
            ready,
            "patch",
            path,
            requestId=str(uuid4()),
            graph=graph,
            addInterfaceIds=["create"],
            **config_edit_version(candidate),
        ),
        200,
    )
    check = candidate["interfaceConfig"]["validation"]["scenarios"][0]
    assert check["status"] == "incomplete"
    assert [gap["code"] for gap in check["gaps"]] == ["runtime_state_unverified"]
    adopted = config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, candidate)), 200
    )
    assert (
        config_data(
            config_command(
                ready,
                "post",
                "/scenario-collection/preview",
                scenarioId="order",
                candidateId=adopted["candidateId"],
                contentToken=adopted["contentToken"],
            ),
            409,
        )["reason"]
        == "scenario_incomplete"
    )


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_unified_scenario_current_guard_and_exact_adoption_history(dfmr_candidate, monkeypatch):
    ready, _ = dfmr_candidate
    _, member = account(ready.api, "scenario-review-member")
    config_data(
        ready.api.post(
            f"/v1/projects/{ready.pid}/members",
            headers=ready.headers,
            json={"name": "scenario-review-member", "role": "member"},
        ),
        200,
    )
    viewer = add_viewer(ready)
    graph = {
        "schemaVersion": "api_dependency_graph/1.0",
        "scenarios": [
            scenario_payload(
                "detail", ["create", "detail"], [("create", "detail", "/metadata/id", "/path/id")]
            )
        ],
    }

    def create():
        return config_view(
            ready,
            config_command(
                ready,
                "post",
                "/candidates",
                requestId=str(uuid4()),
                graph=graph,
                interfaceIds=["create", "detail"],
            ),
            201,
        )

    def adopt(candidate, headers):
        receipt = config_data(
            config_command(
                ready, "post", "/adoption", headers=headers, **config_review_body(ready, candidate)
            ),
            200,
        )
        return {
            "candidateId": receipt["candidateId"],
            "contentToken": receipt["contentToken"],
            "scenarioId": "detail",
        }

    def preview(source, *, headers=None):
        return config_command(
            ready, "post", "/scenario-collection/preview", headers=headers, **source
        )

    def import_scene(body, *, headers=None):
        return config_command(ready, "post", "/scenario-collection/import", headers=headers, **body)

    def command(source, name):
        return {**source, "requestId": str(uuid4()), "name": name}

    def check_stale(source, attempted_name):
        assert config_data(preview(source), 409)["reason"] == "concurrent_change"
        assert (
            config_data(import_scene(command(source, attempted_name)), 409)["reason"]
            == "concurrent_change"
        )

    first, second = create(), create()
    history = adopt(first, ready.headers)
    current_a = {**history, "requireCurrent": True}
    assert (
        config_data(preview(current_a, headers=viewer), 200)["contentToken"]
        == history["contentToken"]
    )
    first_request = command(current_a, "Current A")
    initial = config_data(import_scene(first_request), 200)
    assert not initial["replayed"]

    # The owner still holds A while a second authenticated client changes the current adoption.
    source_b = adopt(second, member)
    check_stale(current_a, "Stale after B")
    check_stale({**current_a, "contentToken": source_b["contentToken"]}, "Wrong candidate for B")
    replay = config_data(import_scene(first_request), 200)
    assert replay == {**initial, "replayed": True}
    assert (
        config_data(import_scene({**first_request, "requireCurrent": False}), 409)["reason"]
        == "request_reused"
    )
    assert import_scene(command(current_a, "Viewer denied"), headers=viewer).status_code == 403

    assert (
        config_data(preview(history, headers=viewer), 200)["contentToken"]
        == history["contentToken"]
    )
    historical_request = command(history, "Historical A")
    imported_history = config_data(import_scene(historical_request), 200)
    assert config_data(import_scene({**historical_request, "requireCurrent": False}), 200) == {
        **imported_history,
        "replayed": True,
    }
    assert (
        import_scene(command(history, "Historical viewer denied"), headers=viewer).status_code
        == 403
    )

    checked = Event()
    adopting = Event()
    release_import = Event()
    original_source_read = api_scenario_collection.adopted_configuration
    original_lock = GenerationApplicationScope.lock_parents

    async def pause_after_check(config, source):
        result = await original_source_read(config, source)
        checked.set()
        assert await asyncio.to_thread(release_import.wait, 15)
        return result

    async def observe_adoption_lock(scope, requirement_id, actor_id, parent):
        if scope.action == "review":
            adopting.set()
        await original_lock(scope, requirement_id, actor_id, parent)

    adoption_body = config_review_body(ready, second)
    inflight = command({**source_b, "requireCurrent": True}, "B in flight")
    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as executor:
        patch.setattr(api_scenario_collection, "adopted_configuration", pause_after_check)
        patch.setattr(GenerationApplicationScope, "lock_parents", observe_adoption_lock)
        creation = executor.submit(import_scene, inflight)
        try:
            assert checked.wait(timeout=10)
            adoption = executor.submit(
                config_command, ready, "post", "/adoption", headers=member, **adoption_body
            )
            assert adopting.wait(timeout=10)
            try:
                early = adoption.result(timeout=0.2)
            except TimeoutError:
                pass
            else:
                pytest.fail(f"Adoption finished during the held import: {early.status_code}")
        finally:
            release_import.set()
        assert config_data(creation.result(timeout=15), 200)["importedCaseCount"] == 2
        receipt = config_data(adoption.result(timeout=15), 200)
    newer_b = {**source_b, "contentToken": receipt["contentToken"]}
    assert receipt["candidateId"] == source_b["candidateId"]
    assert newer_b["candidateId"] == source_b["candidateId"]
    assert newer_b["contentToken"] != source_b["contentToken"]
    check_stale({**source_b, "requireCurrent": True}, "Stale after readoption")
    config_data(preview(source_b), 200)
    guarded_newer_b = {**newer_b, "requireCurrent": True}
    assert config_data(preview(guarded_newer_b), 200)["contentToken"] == newer_b["contentToken"]
    assert (
        config_data(import_scene(command(guarded_newer_b, "Current B")), 200)["importedCaseCount"]
        == 2
    )

    async def collection_names(session):
        return (
            await session.scalars(
                sa.select(ApiCollection.name)
                .where(ApiCollection.requirement_id == ready.rid)
                .order_by(ApiCollection.name)
            )
        ).all()

    assert run_in_app(ready, collection_names) == [
        "B in flight",
        "Current A",
        "Current B",
        "Historical A",
    ]


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_unified_candidate_detail_exposes_latest_exact_adoption(dfmr_candidate):
    ready, _ = dfmr_candidate
    graph = {
        "schemaVersion": "api_dependency_graph/1.0",
        "scenarios": [
            scenario_payload(
                "detail", ["create", "detail"], [("create", "detail", "/metadata/id", "/path/id")]
            )
        ],
    }
    first = config_view(
        ready,
        config_command(
            ready,
            "post",
            "/candidates",
            requestId=str(uuid4()),
            graph=graph,
            interfaceIds=["create", "detail"],
        ),
        201,
    )
    route = "/candidates/" + first["candidateId"]
    assert "adoptedSource" not in read(ready, ready.config_path + route)
    source = config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, first)), 200
    )
    derived = config_data(
        config_command(
            ready, "post", route + "/derive", requestId=str(uuid4()), **config_edit_version(first)
        ),
        200,
    )
    second = read(ready, ready.config_path + "/candidates/" + derived["candidateId"])
    assert "adoptedSource" not in second
    config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, second)), 200
    )
    viewer = add_viewer(ready)
    historical = config_data(ready.api.get(ready.config_path + route, headers=viewer), 200)
    assert not historical["isCurrent"]
    identity = historical["adoptedSource"]
    assert identity == {"candidateId": first["candidateId"], "contentToken": source["contentToken"]}
    assert identity["contentToken"] != historical["candidateToken"]
    preview = {"scenarioId": "detail", **identity}
    config_data(
        config_command(ready, "post", "/scenario-collection/preview", headers=viewer, **preview),
        200,
    )
    assert (
        config_command(
            ready,
            "post",
            "/scenario-collection/import",
            headers=viewer,
            **preview,
            requestId=str(uuid4()),
            name="viewer-denied",
        ).status_code
        == 403
    )
    _, outsider = account(ready.api, "scenario-history-outsider")
    assert ready.api.get(ready.config_path + route, headers=outsider).status_code == 403

    async def age_first_receipt(session):
        await session.execute(
            sa.update(AiGenerationReviewReceipt)
            .where(AiGenerationReviewReceipt.result_content_token == identity["contentToken"])
            .values(created_at=datetime.now(UTC) - timedelta(days=1))
        )
        await session.commit()

    run_in_app(ready, age_first_receipt)
    latest = config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, historical)), 200
    )
    assert latest["contentToken"] != identity["contentToken"]
    assert (
        read(ready, ready.config_path + route)["adoptedSource"]["contentToken"]
        == latest["contentToken"]
    )
    config_data(config_command(ready, "post", "/scenario-collection/preview", **preview), 200)


def test_unified_empty_manual_replay_and_access(config_ready):
    ready = config_ready
    current = read(ready, ready.config_path + "/current")
    assert current["capabilities"] == {
        "unifiedEnabled": True,
        "matchEnabled": True,
        "dependencyGraphEnabled": True,
    }
    assert current["interfaceConfig"] is None
    assert current["legacySeed"] is None
    command = {"requestId": str(uuid4())}
    empty = config_view(ready, config_command(ready, "post", "/candidates", **command), 201)
    replay = config_data(config_command(ready, "post", "/candidates", **command), 201)
    assert replay["replayed"] is True and replay["candidateId"] == empty["candidateId"]
    assert (
        config_command(
            ready, "post", "/candidates", **command, interfaceIds=["orders-create"]
        ).status_code
        == 409
    )
    check = config_data(
        config_command(ready, "post", "/adoption/check", **config_review_body(ready, empty)), 200
    )
    assert check["blockingSources"] == [
        {"chainKind": "api", "stage": "interface_config", "reason": "empty_interface_selection"}
    ]
    assert (
        config_command(ready, "post", "/adoption", **config_review_body(ready, empty)).status_code
        == 400
    )
    path = "/candidates/" + empty["candidateId"]
    command = {
        "requestId": str(uuid4()),
        **config_edit_version(empty),
        "addInterfaceIds": ["orders-create", "orders-create"],
    }
    edited = config_view(ready, config_command(ready, "patch", path, **command), 200)
    assert edited["interfaceConfig"]["interfaceIds"] == ["orders-create"]
    assert config_data(config_command(ready, "patch", path, **command), 200)["replayed"]
    stale = config_command(ready, "patch", path, **{**command, "requestId": str(uuid4())})
    assert config_data(stale, 409)["reason"] == "concurrent_change"
    unavailable = config_command(
        ready, "post", "/candidates", requestId=str(uuid4()), interfaceIds=["outside"]
    )
    assert config_data(unavailable, 409)["reason"] == "interface_unavailable"
    _, outsider = account(ready.api, "config-outsider")
    assert (
        config_command(
            ready, "post", "/candidates", headers=outsider, requestId=str(uuid4())
        ).status_code
        == 403
    )
    assert ready.api.get(ready.config_path + path, headers=outsider).status_code == 403
    selected = config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, edited)), 200
    )
    assert selected["continuationAttemptId"] is None
    match_worker_claim(ready, status=204)
    assert (
        config_data(
            config_command(
                ready,
                "patch",
                path,
                requestId=str(uuid4()),
                **config_edit_version(edited),
                removeInterfaceIds=["orders-create"],
            ),
            409,
        )["reason"]
        == "candidate_frozen"
    )
    derived = config_data(
        config_command(
            ready,
            "post",
            path + "/derive",
            requestId=str(uuid4()),
            **config_edit_version(edited),
            removeInterfaceIds=["orders-create"],
        ),
        200,
    )
    assert not read(ready, ready.config_path + "/candidates/" + derived["candidateId"])[
        "interfaceConfig"
    ]["items"]
    assert read(ready, ready.config_path + "/current")["interfaceConfig"]["interfaceIds"] == [
        "orders-create"
    ]


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_empty_capture_source_belongs_to_the_exact_candidate_version(config_ready):
    ready = config_ready
    ready.match_url = ready.config_path

    def no_matches(output):
        output["evidence"][0]["quote"] = "创建订单"
        output["scenarios"][0]["actions"][0]["references"] = []
        output["actionMatches"][0]["assessments"] = []

    first, _ = simulated_match(ready, unified=True, edit=no_matches)
    empty = config_saved(ready, first)
    assert empty["interfaceConfig"]["interfaceIds"] == []
    assert empty["emptyFromCapture"] is True

    second, _ = simulated_match(ready, unified=True)
    assert second["candidateId"] != first["candidateId"]
    latest = read(ready, ready.config_path + "/attempts/latest")["attempt"]
    assert latest["candidateId"] == second["candidateId"]
    assert config_saved(ready, first)["emptyFromCapture"] is True

    hit = config_saved(ready, second)
    assert hit["interfaceConfig"]["interfaceIds"] == ["orders-create"]
    assert "emptyFromCapture" not in hit
    cleared = config_view(
        ready,
        config_command(
            ready,
            "patch",
            "/candidates/" + hit["candidateId"],
            requestId=str(uuid4()),
            **config_edit_version(hit),
            removeInterfaceIds=["orders-create"],
        ),
        200,
    )
    assert cleared["candidateId"] == hit["candidateId"]
    assert cleared["currentAttemptId"] != hit["currentAttemptId"]
    assert cleared["interfaceConfig"]["interfaceIds"] == []
    assert "emptyFromCapture" not in cleared

    derived = config_view(
        ready,
        config_command(
            ready,
            "post",
            f"/candidates/{empty['candidateId']}/derive",
            requestId=str(uuid4()),
            **config_edit_version(empty),
        ),
        200,
    )
    assert derived["candidateId"] != empty["candidateId"]
    assert derived["interfaceConfig"]["interfaceIds"] == []
    assert "emptyFromCapture" not in derived

    manual = config_view(
        ready,
        config_command(ready, "post", "/candidates", requestId=str(uuid4()), interfaceIds=[]),
        201,
    )
    assert manual["interfaceConfig"]["interfaceIds"] == []
    assert "emptyFromCapture" not in manual


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_capture_with_a_supported_but_excluded_interface_is_not_zero_hits(config_ready):
    ready = config_ready
    ready.match_url = ready.config_path
    matched, _ = simulated_match(ready, unified=True)
    hit = config_saved(ready, matched)
    assert hit["interfaceConfig"]["interfaceIds"] == ["orders-create"]
    cleared = config_view(
        ready,
        config_command(
            ready,
            "patch",
            "/candidates/" + hit["candidateId"],
            requestId=str(uuid4()),
            **config_edit_version(hit),
            removeInterfaceIds=["orders-create"],
        ),
        200,
    )
    base = {
        "kind": "candidate",
        "candidateId": cleared["candidateId"],
        **config_edit_version(cleared),
    }
    rematched, _ = simulated_match(ready, unified=True, start_data={"base": base})
    assert rematched["status"] == "succeeded"
    assert rematched["warnings"] == []
    result = config_saved(ready, rematched)
    assert result["interfaceConfig"]["interfaceIds"] == []
    assert json.loads(result["content"])["excludedInterfaceIds"] == ["orders-create"]
    assert "emptyFromCapture" not in result


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_empty_capture_source_requires_complete_historical_evidence(config_ready):
    ready = config_ready
    ready.match_url = ready.config_path

    def no_matches(output):
        output["evidence"][0]["quote"] = "创建订单"
        output["scenarios"][0]["actions"][0]["references"] = []
        output["actionMatches"][0]["assessments"] = []

    first, _ = simulated_match(ready, unified=True, edit=no_matches)
    assert config_saved(ready, first)["emptyFromCapture"] is True

    async def original(session):
        attempt = await session.get(AiGenerationAttempt, first["attemptId"])
        return attempt.input_snapshot_json, attempt.output_content, attempt.output_context_json

    snapshot, output, publication = run_in_app(ready, original)

    async def omit_evidence(session, *, missing):
        attempt = await session.get(AiGenerationAttempt, first["attemptId"])
        frozen = deepcopy(snapshot)
        result = json.loads(output)
        context = deepcopy(publication)
        receipt = context["apiInterfaceConfigRun"]
        if missing in {"catalog", "repositories"}:
            frozen["source"]["apiMatchInput"].pop(missing)
        elif missing == "complete_search":
            frozen["source"]["apiMatchInput"]["repositories"][0]["status"] = "limited"
        elif missing == "warnings":
            receipt.pop("warnings")
        elif missing in {"partial_catalog", "direct_reference_unresolved"}:
            receipt["warnings"] = [missing]
        elif missing == "actions":
            result["actionMatches"] = []
        elif missing == "mode":
            result.pop("matchMode")
        elif missing == "evidence":
            result["evidence"] = []
        elif missing == "literal_evidence":
            result["evidence"].append(
                {"evidenceId": "literal", "sourceBlockId": "B1", "quote": "POST /orders"}
            )
        attempt.input_snapshot_json = frozen
        attempt.output_content = None if missing == "output" else json.dumps(result)
        attempt.output_context_json = context
        await session.commit()

    for missing in (
        "output",
        "mode",
        "actions",
        "evidence",
        "literal_evidence",
        "catalog",
        "repositories",
        "complete_search",
        "warnings",
        "partial_catalog",
        "direct_reference_unresolved",
    ):
        run_in_app(ready, partial(omit_evidence, missing=missing))
        result = config_saved(ready, first)
        assert result["interfaceConfig"]["interfaceIds"] == []
        assert "emptyFromCapture" not in result, missing


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
@pytest.mark.parametrize("truncated", [True, False], ids=["truncated", "literal-as-semantic"])
def test_unresolved_capture_does_not_claim_zero_hits(config_ready, monkeypatch, truncated):
    from testing_agent.repositories import api_interface_match

    ready = config_ready
    ready.match_url = ready.config_path

    async def another_interface(session):
        session.add(
            ApiInterface(
                interface_id="zz-past-cap",
                software_repository_id="frontend-binding",
                name="archive order",
                method="POST",
                path="/orders/archive",
                path_key=path_key("/orders/archive"),
            )
        )
        await session.commit()

    def literal_as_semantic(output):
        output["scenarios"][0]["actions"][0]["references"] = []
        assessment = output["actionMatches"][0]["assessments"][0]
        assessment["fit"] = "semantic"
        assessment["differences"] = [
            {"dimension": "business_identity", "judgment": "supports", "note": "fixture"}
        ]

    if truncated:
        run_in_app(ready, another_interface)
        monkeypatch.setattr(api_interface_match, "CATALOG_REPOSITORY_LIMIT", 1)
    receipt, frozen = simulated_match(
        ready, unified=True, edit=None if truncated else literal_as_semantic
    )
    assert receipt["status"] == "succeeded"
    assert frozen["repositories"][0]["status"] == ("limited" if truncated else "complete")
    warnings = (
        ["direct_reference_unresolved", "partial_catalog"]
        if truncated
        else ["direct_reference_unresolved"]
    )
    assert receipt["warnings"] == warnings
    detail = config_saved(ready, receipt)
    assert detail["interfaceConfig"]["interfaceIds"] == []
    assert "emptyFromCapture" not in detail

    async def omit_recorded_warning(session):
        attempt = await session.get(AiGenerationAttempt, receipt["attemptId"])
        context = deepcopy(attempt.output_context_json)
        context["apiInterfaceConfigRun"]["warnings"] = []
        attempt.output_context_json = context
        await session.commit()

    run_in_app(ready, omit_recorded_warning)
    assert "emptyFromCapture" not in config_saved(ready, receipt)


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_capture_match_evidence_stays_with_the_frozen_automatic_row(config_ready):
    ready = config_ready
    ready.match_url = ready.config_path
    direct_block_id = "d" * 65
    semantic_block_id = "s" * 128

    def set_block_id(output, block_id):
        scenario = output["scenarios"][0]
        scenario["sourceBlockIds"] = scenario["actions"][0]["sourceBlockIds"] = [block_id]
        output["evidence"][0]["sourceBlockId"] = block_id

    def prepare_direct(frozen):
        frozen["materialBlocks"][0]["sourceBlockId"] = direct_block_id

    def direct(output):
        set_block_id(output, direct_block_id)
        output["evidence"][0]["locator"] = "model-supplied locator"
        output["evidence"].append(
            {"evidenceId": "other", "sourceBlockId": direct_block_id, "quote": "创建订单"}
        )
        output["actionMatches"][0]["assessments"][0]["evidenceIds"] = ["other"]

    first, snapshot = simulated_match(
        ready, unified=True, start_path="/candidate-run", prepare_frozen=prepare_direct, edit=direct
    )
    first_detail = config_saved(ready, first)
    first_path = "/candidates/" + first["candidateId"]
    direct_evidence = {
        "sourceBlockId": direct_block_id,
        "locator": snapshot["materialBlocks"][0]["locator"],
        "quote": "POST /orders",
    }
    first_row = first_detail["interfaceConfig"]["items"][0]
    assert first_row["interfaceId"] == "orders-create"
    assert first_row["matchReason"] == "需求材料明确引用此接口"
    assert first_row["matchEvidence"] == direct_evidence
    baseline = BaselineInterfaceConfigSelection.model_validate_json(first_detail["content"])
    assert baseline.interface_ids == ["orders-create"]
    with pytest.raises(ValidationError, match="extra_forbidden"):
        BaselineInterfaceConfigSelection.model_validate(
            {
                **json.loads(first_detail["content"]),
                "matchEvidence": {"orders-create": direct_evidence},
            }
        )
    assert "matchReport" not in first_detail["interfaceConfig"]
    assert set(first) == {
        "attemptId",
        "candidateId",
        "status",
        "warnings",
        "errorCode",
        "errorMessage",
    }

    forged = config_command(
        ready,
        "patch",
        first_path,
        requestId=str(uuid4()),
        **config_edit_version(first_detail),
        matchEvidence={**direct_evidence, "quote": "forged"},
    )
    assert forged.status_code == 400
    config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, first_detail)), 200
    )
    current = read(ready, ready.config_path + "/current")
    assert BaselineInterfaceConfigSelection.model_validate_json(current["content"]) == baseline
    assert current["interfaceConfig"]["items"][0]["matchEvidence"] == direct_evidence
    base = {"base": {"kind": "current", "expectedCurrentToken": current["currentToken"]}}

    def no_matches(output):
        output["actionMatches"][0]["assessments"] = []

    inherited, _ = simulated_match(
        ready, unified=True, start_path="/candidate-run", start_data=base, edit=no_matches
    )
    inherited_detail = config_saved(ready, inherited)
    assert inherited_detail["interfaceConfig"]["items"] == [first_row]
    assert (
        BaselineInterfaceConfigSelection.model_validate_json(inherited_detail["content"])
        == baseline
    )

    async def frozen_base(session):
        attempt = await session.get(AiGenerationAttempt, inherited["attemptId"])
        return attempt.input_snapshot_json["source"]["apiInterfaceConfigRun"]["base"]

    assert (
        BaselineInterfaceConfigSelection.model_validate(run_in_app(ready, frozen_base)) == baseline
    )

    def new_material(frozen):
        frozen["materialBlocks"][0].update(
            text="提交新订单后需要显示提示。", locator="新版 §2", sourceBlockId=semantic_block_id
        )

    def semantic(output):
        set_block_id(output, semantic_block_id)
        output["evidence"][0]["quote"] = "提交新订单"
        output["scenarios"][0]["actions"][0]["references"] = []
        output["actionMatches"][0]["assessments"][0].update(
            fit="semantic",
            differences=[{"dimension": "business", "judgment": "supports", "note": "支持提交"}],
        )

    refreshed, _ = simulated_match(
        ready,
        unified=True,
        start_path="/candidate-run",
        start_data=base,
        prepare_frozen=new_material,
        edit=semantic,
    )
    refreshed_detail = config_saved(ready, refreshed)
    refreshed_row = refreshed_detail["interfaceConfig"]["items"][0]
    assert refreshed_row["matchReason"] == "支持提交"
    assert refreshed_row["matchEvidence"] == {
        "sourceBlockId": semantic_block_id,
        "locator": "新版 §2",
        "quote": "提交新订单",
    }
    config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, refreshed_detail)),
        200,
    )
    viewer = add_viewer(ready)
    historical = config_data(ready.api.get(ready.config_path + first_path, headers=viewer), 200)
    assert historical["interfaceConfig"]["items"] == [first_row]
    assert not historical["isCurrent"] and not historical["editable"]
    assert config_data(ready.api.get(ready.config_path + "/current", headers=viewer), 200)[
        "interfaceConfig"
    ]["items"] == [refreshed_row]
    _, outsider = account(ready.api, "capture-evidence-outsider")
    assert ready.api.get(ready.config_path + first_path, headers=outsider).status_code == 403

    removed = config_view(
        ready,
        config_command(
            ready,
            "post",
            first_path + "/derive",
            requestId=str(uuid4()),
            **config_edit_version(first_detail),
            removeInterfaceIds=["orders-create"],
        ),
        200,
    )
    assert removed["interfaceConfig"]["items"] == []
    readded = config_view(
        ready,
        config_command(
            ready,
            "patch",
            "/candidates/" + removed["candidateId"],
            requestId=str(uuid4()),
            **config_edit_version(removed),
            addInterfaceIds=["orders-create"],
        ),
        200,
    )["interfaceConfig"]["items"][0]
    assert readded["source"] == "manual" and "matchEvidence" not in readded


def test_capture_evidence_uses_only_the_selected_interfaces_short_quotes(config_ready):
    ready = config_ready
    ready.match_url = ready.config_path

    async def add_refund(session):
        session.add(
            ApiInterface(
                interface_id="orders-refund",
                software_repository_id="frontend-binding",
                name="查询退款",
                method="GET",
                path="/refunds",
                path_key=path_key("/refunds"),
            )
        )
        await session.commit()

    run_in_app(ready, add_refund)
    overlong = "历史退款记录" * 135

    def prepare(frozen):
        frozen["materialBlocks"][0]["text"] = f"创建订单。{overlong}。查询退款。"

    def edit(output):
        output["evidence"] = [
            {"evidenceId": key, "sourceBlockId": "B1", "quote": quote}
            for key, quote in (("ev", "创建订单"), ("long", overlong), ("refund", "查询退款"))
        ]
        output["scenarios"][0]["actions"][0]["references"] = []
        output["actionMatches"][0]["assessments"] = [
            {
                "candidateRef": {"interfaceId": interface_id, "recordVersion": 1},
                "fit": "semantic",
                "evidenceIds": evidence_ids,
                "differences": [{"dimension": "business", "judgment": "supports", "note": note}],
            }
            for interface_id, evidence_ids, note in (
                ("orders-create", ["ev"], "支持创建订单"),
                ("orders-refund", ["long", "refund"], "支持查询退款"),
            )
        ]

    attempt, _ = simulated_match(
        ready, unified=True, start_path="/candidate-run", prepare_frozen=prepare, edit=edit
    )
    detail = config_saved(ready, attempt)
    assert [
        (row["interfaceId"], row["matchReason"], row["matchEvidence"]["quote"])
        for row in detail["interfaceConfig"]["items"]
    ] == [
        ("orders-create", "支持创建订单", "创建订单"),
        ("orders-refund", "支持查询退款", "查询退款"),
    ]
    assert overlong not in detail["content"]


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_capture_matches_without_response_fields_and_continues_without_graph(
    config_ready, monkeypatch
):
    ready = config_ready
    for reader in (
        api_interface_config,
        api_interface_config_match,
        api_interface_config_source,
        generation_candidate_adoption,
        generation_source_resolution,
    ):
        monkeypatch.setattr(reader, "InterfaceConfigSelection", BaselineInterfaceConfigSelection)

    async def prepare(session):
        await session.execute(
            sa.update(AiGenerationStageContent)
            .where(
                AiGenerationStageContent.stage == "generate",
                AiGenerationStageContent.content.is_not(None),
            )
            .values(source_candidate_id=None)
        )
        session.add(
            ApiInterface(
                interface_id="orders-manual",
                software_repository_id="frontend-binding",
                name="手工接口",
                method="GET",
                path="/manual",
                path_key=path_key("/manual"),
            )
        )
        await session.commit()

    run_in_app(ready, prepare)
    v1_path, ready.match_url = ready.match_url, ready.config_path

    def response_not_in_summary(output):
        output["matchMode"] = "interface_capture"
        action = output["scenarios"][0]["actions"][0]
        action["references"] = []
        output["evidence"][0]["quote"] = "创建订单"
        assessment = output["actionMatches"][0]["assessments"][0]
        assessment["fit"] = "possible"
        assessment["differences"] = [
            {"dimension": "business_identity", "judgment": "supports", "note": "用于创建订单"},
            {"dimension": "response_switch", "judgment": "unknown", "note": "摘要未标注开关字段"},
        ]

    first, snapshot = simulated_match(
        ready, unified=True, start_path="/candidate-run", edit=response_not_in_summary
    )
    assert not snapshot["profileRef"]
    assert snapshot["matchMode"] == "interface_capture" and "scenarioGraph" not in snapshot
    assert snapshot["skillName"] == "mtx-capture-api-interfaces"
    assert first["status"] == "succeeded"
    assert read(ready, v1_path + "/runs/latest")["run"] is None
    candidate_path = "/candidates/" + first["candidateId"]
    automatic = read(ready, ready.config_path + candidate_path)
    assert automatic["interfaceConfig"]["interfaceIds"] == ["orders-create"]
    assert automatic["interfaceConfig"]["items"][0]["source"] == "automatic"
    assert automatic["interfaceConfig"]["items"][0]["matchReason"] == "用于创建订单"
    semantic_evidence = {
        "sourceBlockId": "B1",
        "locator": snapshot["materialBlocks"][0]["locator"],
        "quote": "创建订单",
    }
    assert automatic["interfaceConfig"]["items"][0]["matchEvidence"] == semantic_evidence
    assert automatic["interfaceConfig"]["graph"] is None
    assert automatic["interfaceConfig"]["validation"] is None
    assert "matchReport" not in automatic["interfaceConfig"]
    assert read(ready, ready.config_path + "/current")["candidateId"] is None
    mixed = config_view(
        ready,
        config_command(
            ready,
            "patch",
            candidate_path,
            requestId=str(uuid4()),
            **config_edit_version(automatic),
            addInterfaceIds=["orders-manual"],
        ),
        200,
    )
    assert [row["source"] for row in mixed["interfaceConfig"]["items"]] == ["automatic", "manual"]
    assert mixed["interfaceConfig"]["graph"] is None
    assert mixed["interfaceConfig"]["items"][0]["matchEvidence"] == semantic_evidence
    assert "matchReason" not in mixed["interfaceConfig"]["items"][1]
    assert "matchEvidence" not in mixed["interfaceConfig"]["items"][1]
    adoption_body = config_review_body(ready, mixed, continueAfter=True, connectionId="llm")
    adopted = config_data(config_command(ready, "post", "/adoption", **adoption_body), 200)
    replay = config_data(config_command(ready, "post", "/adoption", **adoption_body), 200)
    assert adopted["continuationAttemptId"] == replay["continuationAttemptId"]
    assert adopted["continuationAttemptId"], adopted
    claim = match_worker_claim(ready)
    assert claim["attemptId"] == adopted["continuationAttemptId"]
    assert claim["currentStage"] == "interface_extract"
    response = ready.api.get(
        f"/internal/ai-worker/tasks/{claim['taskId']}/snapshot", headers=ready.worker_headers
    )
    frozen = response.json()["run"]
    assert [row["interfaceId"] for row in frozen["interfaces"]] == [
        "orders-create",
        "orders-manual",
    ]
    assert "apiMatchContext" not in frozen and "apiInterfaceConfigRef" not in frozen
    scoped = read(
        ready, ready.bases["api"] + "/stages/interface_extract/attempts/" + claim["attemptId"]
    )
    assert scoped["interfaceConfigRef"]["candidateId"] == mixed["candidateId"]
    assert scoped["confirmationId"] is None
    worker_event(ready, claim, "started")
    extraction = {
        "orders": {"method": "POST", "path": "/orders"},
        "manual": {"method": "GET", "path": "/manual"},
    }
    worker_event(
        ready,
        claim,
        "progress",
        patch=True,
        currentStage="interface_extract",
        stageStatus="waiting_review",
        configJson={"apiExtraction": extraction},
    )
    extract_path = ready.bases["api"] + "/stages/interface_extract"
    adopt(ready, read(ready, extract_path + "/candidates")["items"][0], "api", "interface_extract")
    _, design_run = launch(ready, "api", "api_design")
    design_claim = match_worker_claim(ready)
    assert design_claim["attemptId"] == design_run["attemptId"]
    design = {
        "schemaVersion": "api_test_design/1.0",
        "interfaces": {
            key: {
                **definition,
                "cases": [
                    {"id": key, "title": key, "basis": {}, "expected": {"statusClass": "2xx"}}
                ],
            }
            for key, definition in extraction.items()
        },
    }
    worker_event(ready, design_claim, "started")
    worker_event(
        ready,
        design_claim,
        "progress",
        patch=True,
        currentStage="api_design",
        stageStatus="waiting_review",
        configJson={"apiExtraction": extraction, "apiDesign": design},
    )
    design_path = ready.bases["api"] + "/stages/api_design"
    adopt(ready, read(ready, design_path + "/candidates")["items"][0], "api", "api_design")
    _, generate_run = launch(ready, "api", "generate")
    generate_claim = match_worker_claim(ready)
    assert generate_claim["attemptId"] == generate_run["attemptId"]
    worker_event(ready, generate_claim, "started")
    cases = {
        "cases": [
            {
                "name": key,
                "method": row["method"],
                "urlTemplate": row["path"],
                "bodyType": "none",
                "orderNo": order,
            }
            for order, (key, row) in enumerate(extraction.items(), start=1)
        ]
    }
    worker_event(
        ready,
        generate_claim,
        "completed",
        status="success",
        resultYaml=yaml_module.safe_dump(cases),
        configJson={"apiExtraction": extraction, "apiDesign": design},
    )
    generated = read(ready, ready.bases["api"] + "/stages/generate/candidates")["items"][0]
    assert generated["currentAttemptId"] == generate_claim["attemptId"]
    adopt(ready, generated, "api", "generate")

    removed = config_data(
        config_command(
            ready,
            "post",
            candidate_path + "/derive",
            requestId=str(uuid4()),
            **config_edit_version(mixed),
            removeInterfaceIds=["orders-create"],
        ),
        200,
    )
    removed_view = read(ready, ready.config_path + "/candidates/" + removed["candidateId"])
    base = {
        "kind": "candidate",
        "candidateId": removed["candidateId"],
        **config_edit_version(removed_view),
    }
    empty, _ = simulated_match(
        ready,
        unified=True,
        start_path="/candidate-run",
        start_data={"base": base},
        edit=response_not_in_summary,
    )
    assert empty["status"] == "succeeded"
    assert config_saved(ready, empty)["interfaceConfig"]["interfaceIds"] == ["orders-manual"]
    assert read(ready, ready.config_path + "/current")["candidateId"] == mixed["candidateId"]
    restored = config_view(
        ready,
        config_command(
            ready,
            "patch",
            "/candidates/" + removed["candidateId"],
            requestId=str(uuid4()),
            **config_edit_version(removed_view),
            addInterfaceIds=["orders-create"],
        ),
        200,
    )
    assert restored["interfaceConfig"]["items"][-1]["source"] == "manual"


def test_legacy_seed_preserves_frozen_attempt_and_all_sources_use_same_definitions(
    config_ready, monkeypatch
):
    ready = config_ready
    from support.generation import generation_services

    from testing_agent.repositories.ai_generate_task import AiGenerateTaskRepository
    from testing_agent.repositories.generation_root_inputs import lock_api_generation_source
    from testing_agent.schemas.generation_candidates import CandidateRunRequest
    from testing_agent.services.generation_candidate_dispatch import dispatch_candidate_stage

    async def seed_extraction(session):
        bundle = generation_services(AiGenerateTaskRepository(session))
        match = ApiInterfaceMatch(bundle.chain, ready.rid, ready.user["userId"])
        async with match.transaction("execute") as parent:
            task = await match.ensure_task("api", parent)
            task.interface_ids_json = ["orders-create"]
            root, repositories, definitions = await lock_api_generation_source(
                session, task=task, interface_ids=["orders-create"]
            )
            body = CandidateRunRequest(requestId=uuid4(), connectionId="llm")
            dispatched = await dispatch_candidate_stage(
                session,
                task=task,
                kind="api",
                stage="interface_extract",
                request=body,
                actor_id=ready.user["userId"],
                source={
                    "taskId": task.task_id,
                    "taskType": task.task_type,
                    "requirementId": ready.rid,
                    "sourceType": "interface_library",
                    "apiWorkflowVersion": "api_three_stage/1.0",
                    "interfaces": definitions,
                    "softwareRepositories": repositories,
                    "requirement": {
                        "requirementId": ready.rid,
                        "name": task.name,
                        "instruction": "",
                    },
                    "generationChainManaged": True,
                },
                current_root_hashes={root.key: root.content_hash},
                direct_roots=(root,),
            )
            return (
                task.task_id,
                dispatched.attempt.id,
                body.model_dump(mode="json", by_alias=True, exclude_none=True),
            )

    legacy_task_id, original_attempt_id, original_body = run_in_app(ready, seed_extraction)
    extract_path = ready.bases["api"] + "/stages/interface_extract"
    rejected = ready.api.post(
        extract_path + "/candidate-run",
        headers=ready.headers,
        json={"requestId": str(uuid4()), "connectionId": "llm"},
    )
    assert config_data(rejected, 400)["reason"] == "pending_upstream"
    replay = ready.api.post(
        extract_path + "/candidate-run",
        headers=ready.headers,
        json=original_body,
    )
    assert config_data(replay, 200)["attemptId"] == original_attempt_id
    legacy_claim = match_worker_claim(ready)
    assert original_attempt_id == legacy_claim["attemptId"]

    def snapshot(claim):
        response = ready.api.get(
            f"/internal/ai-worker/tasks/{claim['taskId']}/snapshot", headers=ready.worker_headers
        )
        assert response.status_code == 200, response.text
        return response.json()["run"]

    old_definitions = snapshot(legacy_claim)["interfaces"]
    slot = read(ready, ready.config_path + "/current")
    seed = slot["legacySeed"]
    assert slot["candidateId"] is None and seed["taskId"] == legacy_task_id
    assert seed["runId"] is None
    assert read(ready, ready.config_path + "/legacy-sources")["items"][0]["runId"] is None
    manual = config_view(
        ready,
        config_command(
            ready,
            "post",
            "/candidates",
            requestId=str(uuid4()),
            legacySource={
                "kind": "manual_task",
                "taskId": seed["taskId"],
                "expectedSeedToken": seed["seedToken"],
            },
        ),
        201,
    )
    assert manual["interfaceConfig"]["items"][0]["source"] == "manual"
    # A pre-cutover extraction stays addressable and retains its own input after adoption.
    adopted = config_data(
        config_command(
            ready,
            "post",
            "/adoption",
            **config_review_body(ready, manual, continueAfter=True, connectionId="llm"),
        ),
        200,
    )
    assert adopted["continuationAttemptId"] is None and adopted["continuationError"]
    assert snapshot(legacy_claim)["interfaces"] == old_definitions
    extraction_output = {"orders": {"method": "POST", "path": "/orders"}}
    worker_event(ready, legacy_claim, "started")
    worker_event(
        ready,
        legacy_claim,
        "progress",
        patch=True,
        currentStage="interface_extract",
        stageStatus="waiting_review",
        configJson={"apiExtraction": extraction_output},
    )
    extract_path = ready.bases["api"] + "/stages/interface_extract"
    legacy_extracted = read(ready, extract_path + "/candidates")["items"][0]

    async def alter_historical_task_column(session):
        await session.execute(
            sa.update(AiGenerateTask)
            .where(AiGenerateTask.task_id == legacy_task_id)
            .values(interface_ids_json=["old-column-does-not-determine-downstream"])
        )
        await session.commit()

    run_in_app(ready, alter_historical_task_column)
    _, legacy_design = launch(
        ready, "api", "api_design", [source(legacy_extracted, "api", "interface_extract")]
    )
    historical_design = match_worker_claim(ready)
    assert historical_design["attemptId"] == legacy_design["attemptId"]
    assert snapshot(historical_design)["interfaces"] == old_definitions
    worker_event(ready, historical_design, "started")
    worker_event(
        ready, historical_design, "completed", status="failed", errorMessage="fixture stop"
    )
    _, extraction = launch(ready, "api", "interface_extract")
    pure_manual = match_worker_claim(ready)
    assert pure_manual["attemptId"] == extraction["attemptId"]
    assert snapshot(pure_manual)["interfaces"] == old_definitions
    worker_event(ready, pure_manual, "started")
    worker_event(ready, pure_manual, "completed", status="failed", errorMessage="fixture stop")
    ready.match_url = ready.config_path
    attempt, _ = simulated_match(ready, unified=True, start_path="/candidate-run")
    automatic = read(ready, ready.config_path + "/candidates/" + attempt["candidateId"])
    config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, automatic)), 200
    )
    _, extraction = launch(ready, "api", "interface_extract")
    pure_automatic = match_worker_claim(ready)
    assert pure_automatic["attemptId"] == extraction["attemptId"]
    assert snapshot(pure_automatic)["interfaces"] == old_definitions
    worker_event(ready, pure_automatic, "started")
    worker_event(
        ready,
        pure_automatic,
        "progress",
        patch=True,
        currentStage="interface_extract",
        stageStatus="waiting_review",
        configJson={"apiExtraction": extraction_output},
    )
    extracted = read(ready, extract_path + "/candidates")["items"][0]
    extract_slot = read(ready, extract_path + "/current")
    config_data(
        ready.api.post(
            extract_path + "/adoption",
            headers=ready.headers,
            json={
                "requestId": str(uuid4()),
                "action": "adopt",
                "candidateId": extracted["candidateId"],
                "expectedCurrentToken": extract_slot["currentToken"],
                **config_edit_version(extracted),
            },
        ),
        200,
    )
    config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, manual)), 200
    )
    enabled = api_interface_config.get_settings()
    disabled = replace(
        enabled,
        api_interface_match=replace(enabled.api_interface_match, unified_config_enabled=False),
    )
    monkeypatch.setattr(api_interface_config, "get_settings", lambda: disabled)
    monkeypatch.setattr(api_interface_config_state, "get_settings", lambda: disabled)
    current = read(ready, ready.config_path + "/current")
    assert not current["capabilities"]["unifiedEnabled"]
    assert current["candidateId"] == manual["candidateId"]
    _, design = launch(ready, "api", "api_design")
    design_claim = match_worker_claim(ready)
    assert design_claim["attemptId"] == design["attemptId"]
    assert snapshot(design_claim)["interfaces"] == old_definitions
    basis = read(ready, extract_path + "/current")["basisSources"]
    assert any(item["candidateId"] == automatic["candidateId"] for item in basis)
    worker_event(ready, design_claim, "started")
    worker_event(
        ready,
        design_claim,
        "progress",
        patch=True,
        currentStage="api_design",
        stageStatus="waiting_review",
        configJson={
            "apiExtraction": extraction_output,
            "apiDesign": {
                "schemaVersion": "api_test_design/1.0",
                "interfaces": {
                    "orders": {
                        **extraction_output["orders"],
                        "cases": [
                            {
                                "id": "create",
                                "title": "创建订单",
                                "basis": {},
                                "expected": {"statusClass": "2xx"},
                            }
                        ],
                    }
                },
            },
        },
    )
    designed = read(ready, ready.bases["api"] + "/stages/api_design/candidates")["items"][0]
    design_source = source(designed, "api", "api_design")
    conflict = ready.api.post(
        ready.bases["api"] + "/stages/generate/candidate-run",
        headers=ready.headers,
        json={
            "requestId": str(uuid4()),
            "connectionId": "llm",
            "generationMode": "trial",
            "sourceSelections": [
                source(legacy_extracted, "api", "interface_extract"),
                design_source,
            ],
        },
    )
    assert config_data(conflict, 400)["reason"] == "source_conflict"
    _, generation = launch(
        ready, "api", "generate", [source(extracted, "api", "interface_extract"), design_source]
    )
    generation_claim = match_worker_claim(ready)
    assert generation_claim["attemptId"] == generation["attemptId"]
    assert snapshot(generation_claim)["interfaces"] == old_definitions


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_ambiguous_history_requires_a_precise_capture_base_but_allows_config_writes(config_ready):
    ready = config_ready
    run, frozen = simulated_match(ready)
    confirmed = seed_confirmed_match(ready, run, frozen)
    legacy_path = ready.match_url
    exact_run = read(ready, legacy_path + f"/runs/{run['runId']}")["run"]
    assert exact_run["confirmation"]["confirmationId"] == confirmed["confirmationId"]

    async def seed(session):
        for identifier in ("old-task-1", "old-task-2"):
            session.add(
                AiGenerateTask(
                    task_id=identifier,
                    task_type="api_case_generate",
                    name=identifier,
                    project_id=ready.pid,
                    sprint_id="",
                    requirement_id=ready.rid,
                    creator_user_id=ready.user["userId"],
                    source_type="interface_library",
                    source_content="",
                    interface_ids_json=["orders-create"],
                )
            )
        await session.commit()

    run_in_app(ready, seed)
    current = read(ready, ready.config_path + "/current")
    assert current["legacySeed"] is None and current["legacySourceState"] == "ambiguous"
    assert current["capabilities"]["unifiedEnabled"] and current["capabilities"]["matchEnabled"]
    assert current["autoCaptureBlockedReason"] == "ambiguous_legacy_source"
    stage = next(
        row
        for row in read(ready, ready.bases["api"])["stages"]
        if row["stage"] == "interface_config"
    )
    assert stage["blockedReason"] == current["autoCaptureBlockedReason"]

    viewer = add_viewer(ready)
    assert not read(ready, ready.config_path + "/current", headers=viewer)["capabilities"][
        "unifiedEnabled"
    ]
    path = ready.config_path + "/legacy-sources"
    first = read(ready, path + "?page=1&pageSize=1", headers=viewer)
    assert first["total"] == 3 and len(first["items"]) == 1
    entries = read(ready, path)["items"]
    assert {row["kind"] for row in entries} == {"manual_task", "confirmed_match"}
    seed = next(row for row in entries if row["kind"] == "confirmed_match")
    identity = {
        "kind": "confirmed_match",
        "confirmationId": seed["confirmationId"],
        "expectedSeedToken": seed["seedToken"],
    }
    wrong = {**identity, "expectedSeedToken": "changed"}
    response = config_command(
        ready, "post", "/candidates", requestId=str(uuid4()), legacySource=wrong
    )
    assert config_data(response, 409)["reason"] == "concurrent_change"
    other_project = project(ready.api, ready.headers, "different-project")
    other_req = requirement(ready.api, ready.headers, other_project)
    other_path = ready.config_path.replace(ready.rid, other_req)
    assert read(ready, other_path + "/legacy-sources")["total"] == 0
    response = ready.api.post(
        other_path + "/candidates",
        headers=ready.headers,
        json={"requestId": str(uuid4()), "legacySource": identity},
    )
    assert response.status_code == 404
    assert (
        config_command(
            ready,
            "post",
            "/candidates",
            headers=viewer,
            requestId=str(uuid4()),
            legacySource=identity,
        ).status_code
        == 403
    )
    assert (
        config_data(
            config_command(
                ready,
                "post",
                "/candidate-run",
                requestId=str(uuid4()),
                connectionId="llm",
                base={"kind": "current", "expectedCurrentToken": current["currentToken"]},
            ),
            409,
        )["reason"]
        == "ambiguous_legacy_source"
    )
    empty = config_view(
        ready,
        config_command(ready, "post", "/candidates", requestId=str(uuid4()), interfaceIds=[]),
        201,
    )
    assert empty["interfaceConfig"]["interfaceIds"] == []
    copied = config_view(
        ready,
        config_command(ready, "post", "/candidates", requestId=str(uuid4()), legacySource=identity),
        201,
    )
    assert copied["interfaceConfig"]["interfaceIds"] == ["orders-create"]

    ready.match_url = ready.config_path
    result, _ = simulated_match(
        ready,
        unified=True,
        start_data={
            "base": {
                "kind": "candidate",
                "candidateId": empty["candidateId"],
                **config_edit_version(empty),
            }
        },
    )
    assert result["status"] == "succeeded"
    assert config_saved(ready, result)["interfaceConfig"]["interfaceIds"] == ["orders-create"]
    config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, copied)), 200
    )
    slot = read(ready, ready.config_path + "/current")
    assert slot["candidateId"] == copied["candidateId"] and slot["autoCaptureBlockedReason"] is None

    for path, method in [
        ("/runs", "post"),
        (f"/runs/{run['runId']}/selection", "patch"),
        (f"/runs/{run['runId']}/retry", "post"),
        (f"/runs/{run['runId']}/confirm", "post"),
    ]:
        response = getattr(ready.api, method)(legacy_path + path, headers=ready.headers, json={})
        assert response.status_code == 404
    assert (
        read(ready, legacy_path + "/runs/latest")["run"]["confirmation"]
        == exact_run["confirmation"]
    )


@pytest.mark.mysql
@pytest.mark.parametrize("api", ["mysql"], indirect=True)
def test_unified_mysql_concurrent_adoption_and_replay(config_ready):
    ready = config_ready
    candidate = config_view(
        ready,
        config_command(
            ready, "post", "/candidates", requestId=str(uuid4()), interfaceIds=["orders-create"]
        ),
        201,
    )
    body = config_review_body(ready, candidate)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(lambda _: config_command(ready, "post", "/adoption", **body), range(2))
        )
    values = [config_data(response, 200) for response in responses]
    assert sorted(value["replayed"] for value in values) == [False, True]
    assert len({value["contentToken"] for value in values}) == 1
    fresh = read(ready, ready.config_path + "/current")
    assert fresh["candidateId"] == candidate["candidateId"]
    conflict = config_command(ready, "post", "/adoption", **{**body, "requestId": str(uuid4())})
    assert config_data(conflict, 409)["reason"] == "concurrent_change"


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_unified_resolved_reference_excludes_semantic_substitute(config_ready):
    ready = config_ready

    async def seed(session):
        session.add(
            ApiInterface(
                interface_id="orders-other",
                software_repository_id="frontend-binding",
                name="修改订单",
                method="PATCH",
                path="/orders/{id}",
                path_key=path_key("/orders/{id}"),
            )
        )
        await session.commit()

    run_in_app(ready, seed)

    def edit(output):
        output["actionMatches"][0]["assessments"][0]["differences"] = [
            {"dimension": "business_identity", "judgment": "supports", "note": "订单"}
        ]

    ready.match_url = ready.config_path
    attempt, _ = simulated_match(
        ready,
        interface_id="orders-other",
        fit="semantic",
        edit=edit,
        unified=True,
        start_path="/candidate-run",
    )
    assert attempt["status"] == "succeeded"
    empty = config_saved(ready, attempt)
    assert empty["editable"] and not empty["interfaceConfig"]["items"]
    checked = config_data(
        config_command(ready, "post", "/adoption/check", **config_review_body(ready, empty)), 200
    )
    assert not checked["canAdopt"]
    assert [item["reason"] for item in checked["blockingSources"]] == ["empty_interface_selection"]
    saved = config_view(
        ready,
        config_command(
            ready,
            "patch",
            "/candidates/" + empty["candidateId"],
            requestId=str(uuid4()),
            **config_edit_version(empty),
            addInterfaceIds=["orders-other"],
        ),
        200,
    )
    assert saved["interfaceConfig"]["interfaceIds"] == ["orders-other"]
    assert saved["interfaceConfig"]["items"][0]["source"] == "manual"


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_unified_unresolved_reference_excludes_semantic_substitute(config_ready):
    ready = config_ready

    async def move(session):
        await session.execute(
            sa.update(ApiInterface)
            .where(ApiInterface.interface_id == "orders-create")
            .values(
                name="修改订单",
                method="PATCH",
                path="/orders/update",
                path_key=path_key("/orders/update"),
            )
        )
        await session.commit()

    run_in_app(ready, move)

    def edit(output):
        match = output["actionMatches"][0]
        match["assessments"][0]["differences"] = [
            {"dimension": "business_identity", "judgment": "supports", "note": "订单"}
        ]

    ready.match_url = ready.config_path
    attempt, frozen = simulated_match(
        ready, fit="semantic", edit=edit, unified=True, start_path="/candidate-run"
    )
    assert [(row["method"], row["path"]) for row in frozen["catalog"]] == [
        ("PATCH", "/orders/update")
    ]
    assert attempt["status"] == "succeeded"
    assert config_saved(ready, attempt)["interfaceConfig"]["interfaceIds"] == []
    assert "direct_reference_unresolved" in attempt["warnings"]


@pytest.mark.parametrize("repo_status", ["limited", "failed"])
@pytest.mark.parametrize(
    "anchor",
    [
        "unscoped",
        "repository",
        "interface_id",
        "omitted_route",
        "omitted_path",
        "omitted_inline_path",
        "omitted_adjacent_path",
        "omitted_id",
        "omitted_standalone_uuid",
        "omitted_unknown_id",
        "omitted_compact_id",
        "business",
    ],
)
def test_capture_preserves_proved_anchors_with_incomplete_repository_search(
    config_ready, repo_status, anchor
):
    ready = config_ready
    ready.match_url = ready.config_path
    quote = {
        "unscoped": "POST /orders",
        "repository": "frontend-binding POST /orders",
        "interface_id": "orders-create POST /orders",
        "omitted_route": "POST /orders",
        "omitted_path": "/orders",
        "omitted_inline_path": "调用 `/orders`。",
        "omitted_adjacent_path": "调用/unlisted/{orderId}。",
        "omitted_id": "orders-create",
        "omitted_standalone_uuid": "`59fe7c7b-34af-4ce9-97f3-efd68ade5521`。",
        "omitted_unknown_id": "全局接口 ID：{59FE7C7B-34AF-4CE9-97F3-EFD68ADE5521}。",
        "omitted_compact_id": "接口标识为 59fe7c7b34af4ce997f3efd68ade5521。",
        "business": "创建订单/退款并保留日期 2026/12/10",
    }[anchor]

    def prepare(frozen):
        frozen["repositories"].append(
            {"softwareRepositoryId": "other-binding", "status": repo_status}
        )
        frozen["materialBlocks"][0]["text"] = quote

    def edit(output):
        output["evidence"][0]["quote"] = quote
        refs = output["scenarios"][0]["actions"][0]["references"]
        if anchor == "repository":
            refs[0]["softwareRepositoryId"] = "frontend-binding"
        elif anchor == "interface_id":
            refs.append(
                {"kind": "interface_id", "interfaceId": "orders-create", "evidenceId": "ev"}
            )
        elif anchor.startswith("omitted") or anchor == "business":
            refs.clear()
            assessment = output["actionMatches"][0]["assessments"][0]
            assessment["fit"] = "semantic"
            assessment["differences"] = [
                {"dimension": "business", "judgment": "supports", "note": "支持创建订单"}
            ]

    attempt, _ = simulated_match(
        ready, unified=True, start_path="/candidate-run", prepare_frozen=prepare, edit=edit
    )
    assert attempt["status"] == "succeeded"
    selection = config_saved(ready, attempt)["interfaceConfig"]
    assert "partial_catalog" in attempt["warnings"]
    if anchor == "unscoped" or anchor.startswith("omitted"):
        assert selection["interfaceIds"] == []
        assert "direct_reference_unresolved" in attempt["warnings"]
    else:
        assert selection["interfaceIds"] == ["orders-create"]
        assert selection["items"][0]["matchReason"] == (
            "支持创建订单" if anchor == "business" else "需求材料明确引用此接口"
        )
        assert "direct_reference_unresolved" not in attempt["warnings"]


@pytest.mark.parametrize("repo_status", ["failed", "limited", "complete"])
@pytest.mark.parametrize(
    ("quote_template", "semantic"),
    [
        ("查询退款时使用 **接口 ID**：{identifier}。", False),
        ("调用 `接口`　`ID` ： `{identifier}`。", False),
        ("调用 ***接口 `ID`***：　`{identifier}`。", False),
        ("Use the __API_ID:__ `{identifier}` to look up refunds.", False),
        ("`{identifier}` 是全局 *接口标识*。", False),
        ("查询订单 {identifier} 的退款记录", True),
        ("查询 **订单 ID**：`{identifier}` 的退款记录", True),
    ],
    ids=["bold", "split-code", "nested", "english", "suffix", "business", "formatted-business"],
)
def test_capture_uuid_evidence_respects_formatted_labels_at_every_catalog_status(
    config_ready, repo_status, quote_template, semantic
):
    ready = config_ready
    ready.match_url = ready.config_path
    quote = quote_template.format(identifier="550e8400-e29b-41d4-a716-446655440000")

    def prepare(frozen):
        frozen["repositories"].append(
            {"softwareRepositoryId": "other-binding", "status": repo_status}
        )
        frozen["materialBlocks"][0]["text"] = quote

    def edit(output):
        output["evidence"][0]["quote"] = quote
        output["scenarios"][0]["actions"][0]["references"] = []
        assessment = output["actionMatches"][0]["assessments"][0]
        assessment["fit"] = "semantic"
        assessment["differences"] = [
            {"dimension": "business", "judgment": "supports", "note": "查询订单退款记录"}
        ]

    attempt, _ = simulated_match(
        ready, unified=True, start_path="/candidate-run", prepare_frozen=prepare, edit=edit
    )
    assert attempt["status"] == "succeeded"
    selection = config_saved(ready, attempt)["interfaceConfig"]
    assert selection["interfaceIds"] == (["orders-create"] if semantic else [])
    if semantic:
        assert selection["items"][0]["matchReason"] == "查询订单退款记录"
    assert ("partial_catalog" in attempt["warnings"]) == (repo_status != "complete")
    assert ("direct_reference_unresolved" in attempt["warnings"]) == (not semantic)


def test_unified_duplicate_manual_add_keeps_version_and_replays(config_ready):
    ready = config_ready
    candidate = config_view(
        ready,
        config_command(
            ready, "post", "/candidates", requestId=str(uuid4()), interfaceIds=["orders-create"]
        ),
        201,
    )
    path = "/candidates/" + candidate["candidateId"]
    command = {
        "requestId": str(uuid4()),
        **config_edit_version(candidate),
        "addInterfaceIds": ["orders-create"],
    }
    receipt = config_data(config_command(ready, "patch", path, **command), 200)
    # The write receipt narrows to candidate identity and version; the detail is a separate read.
    assert receipt == {
        "candidateId": candidate["candidateId"],
        "candidateToken": candidate["candidateToken"],
        "snapshotId": candidate["snapshotId"],
        "currentAttemptId": candidate["currentAttemptId"],
        "replayed": False,
    }
    assert config_data(config_command(ready, "patch", path, **command), 200) == {
        **receipt,
        "replayed": True,
    }


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
@pytest.mark.parametrize("boundary", ["claim", "snapshot", "completed", "connection"])
def test_unified_worker_rechecks_authority(config_ready, boundary):
    ready = config_ready
    user, member = account(ready.api, "review-downgraded")
    assert (
        ready.api.post(
            f"/v1/projects/{ready.pid}/members",
            headers=ready.headers,
            json={"name": "review-downgraded", "role": "member"},
        ).status_code
        == 200
    )

    async def seed(session):
        session.add(
            IntegrationConnection(
                connection_id="member-model",
                user_id=user["userId"],
                project_id=ready.pid,
                provider="llm",
                name="member-model",
                status="active",
                secret_json={"apiKey": "fixture"},
            )
        )
        await session.commit()

    run_in_app(ready, seed)
    candidate = config_view(
        ready,
        config_command(
            ready, "post", "/candidates", requestId=str(uuid4()), interfaceIds=["orders-create"]
        ),
        201,
    )
    adoption = config_data(
        config_command(
            ready,
            "post",
            "/adoption",
            headers=member,
            **config_review_body(ready, candidate, continueAfter=True, connectionId="member-model"),
        ),
        200,
    )
    assert adoption["continuationAttemptId"]
    claim = None if boundary == "claim" else match_worker_claim(ready)
    if boundary == "completed":
        assert claim is not None
        worker_event(ready, claim, "started")
    if boundary == "connection":

        async def deactivate(session):
            connection = await session.scalar(
                sa.select(IntegrationConnection).where(
                    IntegrationConnection.connection_id == "member-model"
                )
            )
            connection.status = "disabled"
            await session.commit()

        run_in_app(ready, deactivate)
    else:
        assert (
            ready.api.patch(
                f"/v1/projects/{ready.pid}/members/{user['userId']}",
                headers=ready.headers,
                json={"role": "viewer"},
            ).status_code
            == 200
        )
    attempt_path = (
        ready.bases["api"]
        + "/stages/interface_extract/attempts/"
        + adoption["continuationAttemptId"]
    )
    if boundary == "claim":
        match_worker_claim(ready, status=204)
    else:
        assert claim is not None
        if boundary == "completed":
            worker_event(
                ready,
                claim,
                "completed",
                expected_status=403,
                status="failed",
                errorMessage="fixture",
            )
            worker_event(ready, claim, "completed", status="failed", errorMessage="fixture")
        else:
            response = ready.api.get(
                f"/internal/ai-worker/tasks/{claim['taskId']}/snapshot",
                headers=ready.worker_headers,
            )
            assert response.status_code == 403
            attempt = ready.api.get(attempt_path, headers=member)
            assert config_data(attempt, 200)["status"] == "claimed"
            worker_event(ready, claim, "started", expected_status=403)
    attempt = ready.api.get(attempt_path, headers=member)
    assert config_data(attempt, 200)["status"] == "failed"
    assert read(ready, ready.config_path + "/current")["candidateId"] == candidate["candidateId"]


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_unified_continuation_recovers_exact_adoption_and_latest_retry(config_ready):
    ready = config_ready
    path = ready.config_path + "/continuation"

    def continuation(candidate=None, token=None):
        params = {"candidateId": candidate, "contentToken": token} if candidate else {}
        return config_data(ready.api.get(path, headers=ready.headers, params=params), 200)[
            "continuation"
        ]

    def retry(token, expected_attempt_id):
        return ready.api.post(
            ready.bases["api"] + "/stages/interface_extract/candidate-run",
            headers=ready.headers,
            json={
                "connectionId": "llm",
                "requestId": str(uuid4()),
                "continuationRetry": {"expectedAttemptId": expected_attempt_id},
                "requiredCurrentSource": {
                    "chainKind": "api",
                    "stage": "interface_config",
                    "sourceKind": "current",
                    "expectedCurrentToken": token,
                },
            },
        )

    assert continuation() is None
    a, b = [
        config_view(
            ready,
            config_command(
                ready, "post", "/candidates", requestId=str(uuid4()), interfaceIds=["orders-create"]
            ),
            201,
        )
        for _ in range(2)
    ]
    adoption = config_data(
        config_command(
            ready, "post", "/adoption", **config_review_body(ready, a, continueAfter=True)
        ),
        200,
    )
    token = adoption["contentToken"]
    assert adoption["continuationAttemptId"] is None and adoption["continuationError"]
    missing = continuation()
    assert missing == continuation(a["candidateId"], token)
    assert missing["snapshotId"] == a["snapshotId"] and missing["contentToken"] == token
    assert missing["attemptId"] is None and missing["errorCode"] == "continuation_not_queued"
    assert missing["errorMessage"]

    first = config_data(retry(token, None), 200)
    claim = match_worker_claim(ready)
    assert claim["attemptId"] == first["attemptId"]
    worker_event(ready, claim, "started")
    worker_event(ready, claim, "completed", status="failed", errorMessage="fixture")
    failed = continuation()
    assert failed["attemptId"] == claim["attemptId"] and failed["errorCode"] == "extraction_failed"

    second = config_data(retry(token, failed["attemptId"]), 200)
    latest = continuation()
    assert latest["attemptId"] == second["attemptId"] and not latest["errorCode"]
    assert latest == continuation(a["candidateId"], token)
    assert config_data(retry(token, failed["attemptId"]), 409) == {
        "reason": "continuation_changed",
        "attemptId": second["attemptId"],
    }
    replaced = config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, b)), 200
    )
    assert continuation() is None and latest == continuation(a["candidateId"], token)
    assert config_data(retry(replaced["contentToken"], None), 409) == {
        "reason": "continuation_changed",
        "attemptId": None,
    }

    wrong = ready.api.get(
        path,
        headers=ready.headers,
        params={
            "candidateId": b["candidateId"],
            "contentToken": token,
        },
    )
    assert wrong.status_code == 404
    partial = ready.api.get(
        path, headers=ready.headers, params={"contentToken": replaced["contentToken"]}
    )
    assert partial.status_code == 400
    assert config_data(retry(token, failed["attemptId"]), 400)["reason"] == "concurrent_change"

    readopt = config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, a)), 200
    )
    assert readopt["contentToken"] != token
    assert continuation() is None and latest == continuation(a["candidateId"], token)


def test_unified_continuation_recovers_old_reserved_attempt_without_frozen_token(config_ready):
    ready = config_ready
    candidate = config_view(
        ready,
        config_command(
            ready, "post", "/candidates", requestId=str(uuid4()), interfaceIds=["orders-create"]
        ),
        201,
    )
    adopted = config_data(
        config_command(
            ready,
            "post",
            "/adoption",
            **config_review_body(ready, candidate, continueAfter=True, connectionId="llm"),
        ),
        200,
    )
    attempt_id = adopted["continuationAttemptId"]

    async def use_old_snapshot(session):
        attempt = await session.get(AiGenerationAttempt, attempt_id)
        snapshot = deepcopy(attempt.input_snapshot_json)
        snapshot["source"]["apiInterfaceConfigRef"].pop("contentToken")
        attempt.input_snapshot_json = snapshot
        await session.commit()

    run_in_app(ready, use_old_snapshot)
    result = read(ready, ready.config_path + "/continuation")["continuation"]
    assert result["attemptId"] == attempt_id
    assert result["contentToken"] == adopted["contentToken"]


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_precutover_capture_publishes_with_bound_and_unbound_manual_history(
    config_ready, monkeypatch
):
    from support.generation import generation_services

    from testing_agent.repositories.ai_generate_task import AiGenerateTaskRepository

    ready = config_ready
    ready.match_url = ready.config_path
    queue_attempt = ApiInterfaceMatch.queue_attempt

    async def seed(session):
        chain = generation_services(AiGenerateTaskRepository(session)).chain
        match = ApiInterfaceMatch(chain, ready.rid, ready.user["userId"])
        async with match.transaction("write") as parent:
            task = await match.ensure_task("api", parent)
            task.interface_ids_json = ["orders-create"]
            session.add(
                AiGenerateTask(
                    task_id="unbound-historical-task",
                    task_type="api_case_generate",
                    project_id=ready.pid,
                    sprint_id="",
                    requirement_id=ready.rid,
                    creator_user_id=ready.user["userId"],
                    name="旧手工来源",
                    source_type="interface_library",
                    source_content="",
                    interface_ids_json=["orders-create"],
                )
            )

    run_in_app(ready, seed)
    assert read(ready, ready.config_path + "/legacy-sources")["total"] == 2
    denied = config_command(
        ready, "post", "/candidate-run", requestId=str(uuid4()), connectionId="llm"
    )
    assert config_data(denied, 409)["reason"] == "ambiguous_legacy_source"

    async def queue_old_snapshot(service, task, kind, stage, request, root, source):
        # The old admission preferred the bound task and froze an empty implicit base.
        target = source["apiInterfaceConfigRun"]
        assert target["base"]["interfaceIds"] == [] and target.pop("baseRef") is None
        del target["knownBase"]
        return await queue_attempt(service, task, kind, stage, request, root, source)

    with monkeypatch.context() as precutover:
        precutover.setattr(
            api_interface_config_match, "legacy_interface_source_count", AsyncMock(return_value=1)
        )
        precutover.setattr(ApiInterfaceMatch, "queue_attempt", queue_old_snapshot)
        result, frozen = simulated_match(ready, unified=True, edit=lambda _: precutover.undo())

    assert frozen["skillName"] == "mtx-capture-api-interfaces"
    assert result["status"] == "succeeded" and result["warnings"] == []
    assert config_saved(ready, result)["interfaceConfig"]["interfaceIds"] == ["orders-create"]
    assert read(ready, ready.config_path + "/candidates")["total"] == 1


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
@pytest.mark.parametrize(
    ("status", "selection"),
    [
        ("failed", None),
        ("canceled", None),
        ("canceled", "draft"),
        ("canceled", "adopted"),
        ("catalog_failure", "adopted"),
    ],
)
def test_config_failure_overview_uses_safe_exact_attempt_projection(
    config_ready, monkeypatch, status, selection
):
    ready = config_ready
    if selection:
        candidate = config_view(
            ready,
            config_command(
                ready,
                "post",
                "/candidates",
                requestId=str(uuid4()),
                interfaceIds=["orders-create"],
            ),
            201,
        )
        if selection == "adopted":
            config_data(
                config_command(ready, "post", "/adoption", **config_review_body(ready, candidate)),
                200,
            )
    if status == "catalog_failure":

        async def failed_catalog(_session, _repositories, statuses):
            for row in statuses:
                row["status"] = "failed"
            return []

        monkeypatch.setattr(api_interface_config_match, "read_catalog", failed_catalog)

    request = {"requestId": str(uuid4()), "connectionId": "llm"}
    receipt = config_data(config_command(ready, "post", "/candidate-run", **request), 202)
    attempt_id = receipt["attemptId"]
    marker = "SYNTHETIC_RAW_WORKER_DIAGNOSTIC"
    if status != "catalog_failure":
        claim = match_worker_claim(ready, ["api_interface_capture/1.0"])
        assert attempt_id == claim["attemptId"]
        worker_event(ready, claim, "started")
        worker_event(ready, claim, "completed", status=status, errorMessage=marker)

    viewer = add_viewer(ready)
    exact = read(ready, ready.config_path + f"/attempts/{attempt_id}", headers=viewer)["attempt"]
    assert read(ready, ready.config_path + "/attempts/latest", headers=viewer)["attempt"] == exact
    overview = read(ready, ready.bases["api"], headers=viewer)
    stage = next(item for item in overview["stages"] if item["stage"] == "interface_config")
    assert marker not in json.dumps(overview) and marker not in json.dumps(exact)
    assert stage["state"] == exact["status"] == "failed"
    assert stage["failureRunId"] == exact["attemptId"] == attempt_id
    assert (
        stage["errorCode"]
        == exact["errorCode"]
        == ("repo_query_failed" if status == "catalog_failure" else "match_failed")
    )
    assert stage["errorMessage"] == exact["errorMessage"]
    assert stage["failedAt"] is not None
    assert stage["activeRunId"] == "" and not overview["busy"]
    if status == "canceled":
        retry = config_data(
            config_command(
                ready,
                "post",
                "/candidate-run",
                requestId=str(uuid4()),
                connectionId="llm",
                retryAttemptId=attempt_id,
            ),
            202,
        )
        assert retry["status"] == "queued" and retry["attemptId"] != attempt_id


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
@pytest.mark.parametrize("write_kind", ["adopt", "edit"])
@pytest.mark.parametrize("write_after_failure", [True, False])
def test_config_overview_orders_same_second_capture_failure_and_write(
    config_ready, write_kind, write_after_failure
):
    from testing_agent.repositories import generation_candidate_storage
    from testing_agent.services.stage_storage import worker

    ready = config_ready
    draft = config_view(
        ready,
        config_command(
            ready, "post", "/candidates", requestId=str(uuid4()), interfaceIds=["orders-create"]
        ),
        201,
    )
    receipt = config_data(
        config_command(ready, "post", "/candidate-run", requestId=str(uuid4()), connectionId="llm"),
        202,
    )
    claim = match_worker_claim(ready, ["api_interface_capture/1.0"])
    assert claim["attemptId"] == receipt["attemptId"]
    worker_event(ready, claim, "started")
    second = (datetime.now(UTC) + timedelta(seconds=1)).replace(microsecond=0)

    def clock(microseconds):
        class FixedTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return second.replace(microsecond=microseconds)

        return FixedTime

    def write(microseconds):
        if write_kind == "adopt":
            with patch.object(generation_candidate_storage, "datetime", clock(microseconds)):
                config_data(
                    config_command(ready, "post", "/adoption", **config_review_body(ready, draft)),
                    200,
                )
        else:
            with patch.object(api_interface_config, "datetime", clock(microseconds)):
                config_data(
                    config_command(
                        ready,
                        "patch",
                        "/candidates/" + draft["candidateId"],
                        requestId=str(uuid4()),
                        removeInterfaceIds=["orders-create"],
                        **config_edit_version(draft),
                    ),
                    200,
                )

    if not write_after_failure:
        write(100_000)
    with patch.object(worker, "datetime", clock(100_000 if write_after_failure else 300_000)):
        worker_event(ready, claim, "completed", status="canceled", errorMessage="synthetic")
    if write_after_failure:
        write(300_000)

    exact = read(ready, ready.config_path + "/attempts/" + claim["attemptId"])["attempt"]
    assert exact["status"] == "failed"
    stage = next(
        item
        for item in read(ready, ready.bases["api"])["stages"]
        if item["stage"] == "interface_config"
    )
    if write_after_failure:
        assert stage["state"] == ("approved" if write_kind == "adopt" else "draft"), stage
        assert (
            stage["failureRunId"] == "" and "errorCode" not in stage and not stage["errorMessage"]
        )
    else:
        assert stage["state"] == "failed" and stage["failureRunId"] == exact["attemptId"]
        assert (
            stage["errorCode"] == exact["errorCode"]
            and stage["errorMessage"] == exact["errorMessage"]
        )


def test_config_overview_keeps_the_stage_and_draft_when_writes_are_disabled(
    config_ready, monkeypatch
):
    ready = config_ready
    settings = api_interface_config.get_settings()

    def set_flags(*, writes, auto):
        changed = replace(
            settings,
            api_interface_match=replace(
                settings.api_interface_match,
                unified_config_enabled=writes,
                enabled=auto,
                generation_enabled=auto,
            ),
        )
        monkeypatch.setattr(api_interface_config, "get_settings", lambda: changed)
        monkeypatch.setattr(api_interface_config_state, "get_settings", lambda: changed)
        monkeypatch.setattr(api_interface_match_gate, "get_settings", lambda: changed)

    def views():
        slot = read(ready, ready.config_path + "/current")
        stage = next(
            item
            for item in read(ready, ready.bases["api"])["stages"]
            if item["stage"] == "interface_config"
        )
        assert stage["blockedReason"] == slot["autoCaptureBlockedReason"] == "disabled"
        return slot, stage

    set_flags(writes=False, auto=False)
    slot, stage = views()
    assert slot["currentToken"] == "uninitialized" and stage["state"] == "not_started"
    set_flags(writes=True, auto=False)
    slot, _ = views()
    assert slot["capabilities"]["unifiedEnabled"] and not slot["capabilities"]["matchEnabled"]
    request = {"requestId": str(uuid4()), "interfaceIds": ["orders-create"]}
    endpoint = "/candidates"
    draft = config_view(ready, config_command(ready, "post", endpoint, **request), 201)
    assert draft["editable"]
    set_flags(writes=False, auto=False)
    slot, stage = views()
    assert slot["candidateId"] is None and stage["state"] == "draft"
    assert not read(ready, ready.config_path + "/candidates/" + draft["candidateId"])["editable"]
    assert config_data(config_command(ready, "post", endpoint, **request), 201)["replayed"]
    assert (
        config_data(
            config_command(ready, "post", endpoint, **{**request, "requestId": str(uuid4())}), 409
        )["reason"]
        == "api_interface_config_disabled"
    )


def test_unified_current_recovers_only_actionable_legacy_match_run(config_ready):
    ready = config_ready

    def current():
        return read(ready, ready.config_path + "/current")

    assert current()["legacyMatchRunId"] is None

    def check_active(_output):
        old_id = current()["legacyMatchRunId"]
        assert old_id
        error = config_data(
            config_command(
                ready, "post", "/candidate-run", requestId=str(uuid4()), connectionId="llm"
            ),
            409,
        )
        assert error["reason"] == "stage_active" and error["legacyMatchRunId"] == old_id

    run, frozen = simulated_match(ready, edit=check_active)
    assert current()["legacyMatchRunId"] == run["runId"]
    run_path = ready.match_url + f"/runs/{run['runId']}"
    seed_confirmed_match(ready, run, frozen)
    assert current()["legacyMatchRunId"] is None
    assert read(ready, run_path)["run"]["status"] == "confirmed"


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
@pytest.mark.parametrize("arrival", ["queued", "completed", "competing"])
def test_unified_adoption_replay_never_requeues_extraction(config_ready, monkeypatch, arrival):
    ready = config_ready
    previous = config_view(
        ready,
        config_command(
            ready, "post", "/candidates", requestId=str(uuid4()), interfaceIds=["orders-create"]
        ),
        201,
    )
    config_data(
        config_command(ready, "post", "/adoption", **config_review_body(ready, previous)),
        200,
    )
    _, occupied = launch(ready, "api", "interface_extract")
    blocker = match_worker_claim(ready)
    assert blocker["attemptId"] == occupied["attemptId"]
    candidate = config_view(
        ready,
        config_command(
            ready,
            "post",
            "/candidates",
            requestId=str(uuid4()),
            interfaceIds=["orders-create"],
        ),
        201,
    )
    adoption_body = config_review_body(ready, candidate, continueAfter=True, connectionId="llm")

    def adopt_again():
        return config_data(config_command(ready, "post", "/adoption", **adoption_body), 200)

    adopted = adopt_again()
    assert adopted["continuationAttemptId"] is None and adopted["continuationError"]
    worker_event(ready, blocker, "started")
    worker_event(ready, blocker, "completed", status="failed", errorMessage="fixture")
    token = adopted["contentToken"]
    retry_id = uuid4()
    retry_body = {
        "requestId": str(retry_id),
        "connectionId": "llm",
        "continuationRetry": {"expectedAttemptId": None},
        "requiredCurrentSource": {
            "chainKind": "api",
            "stage": "interface_config",
            "sourceKind": "current",
            "expectedCurrentToken": token,
        },
    }
    extraction_path = ready.bases["api"] + "/stages/interface_extract"

    def retry():
        return config_data(
            ready.api.post(
                extraction_path + "/candidate-run",
                headers=ready.headers,
                json=retry_body,
            ),
            200,
        )

    if arrival == "competing":
        retry_arrived = Event()
        let_retry_dispatch = Event()
        original_run = CandidateDispatchApplication.run

        async def pause_retry(self, **kwargs):
            if kwargs["request"].request_id == retry_id:
                retry_arrived.set()
                assert await asyncio.to_thread(let_retry_dispatch.wait, 10)
            return await original_run(self, **kwargs)

        monkeypatch.setattr(CandidateDispatchApplication, "run", pause_retry)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(retry)
            try:
                assert retry_arrived.wait(10)
                competing_replay = adopt_again()
                assert competing_replay["replayed"]
                assert competing_replay["continuationAttemptId"] is None
            finally:
                let_retry_dispatch.set()
            retried = future.result(timeout=10)
    else:
        retried = retry()

    attempt_id = retried["attemptId"]
    if arrival != "queued":
        claim = match_worker_claim(ready)
        assert claim["attemptId"] == attempt_id
        worker_event(ready, claim, "started")
        worker_event(
            ready,
            claim,
            "progress",
            patch=True,
            currentStage="interface_extract",
            stageStatus="waiting_review",
            configJson={"apiExtraction": {"orders": {"method": "POST", "path": "/orders"}}},
        )
    replayed = adopt_again()
    assert replayed["replayed"] and replayed["contentToken"] == token
    assert replayed["continuationAttemptId"] == attempt_id
    assert (
        read(ready, ready.config_path + "/continuation")["continuation"]["attemptId"] == attempt_id
    )
    explicit_replay = retry()
    assert explicit_replay["replayed"] and explicit_replay["attemptId"] == attempt_id
    retry_body["continuationRetry"] = {"expectedAttemptId": attempt_id}
    retry_response = ready.api.post(
        extraction_path + "/candidate-run", headers=ready.headers, json=retry_body
    )
    assert retry_response.status_code == 400
    if arrival == "queued":
        assert match_worker_claim(ready)["attemptId"] == attempt_id
    match_worker_claim(ready, status=204)


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_unified_initial_continuation_reuses_concurrent_explicit_attempt(config_ready, monkeypatch):
    ready = config_ready
    candidate = config_view(
        ready,
        config_command(
            ready,
            "post",
            "/candidates",
            requestId=str(uuid4()),
            interfaceIds=["orders-create"],
        ),
        201,
    )
    initial_arrived = Event()
    let_initial_dispatch = Event()
    original_run = CandidateDispatchApplication.run

    async def pause_initial(self, **kwargs):
        if kwargs.get("continuation_candidate_id"):
            initial_arrived.set()
            assert await asyncio.to_thread(let_initial_dispatch.wait, 10)
        return await original_run(self, **kwargs)

    monkeypatch.setattr(CandidateDispatchApplication, "run", pause_initial)
    adoption_body = config_review_body(ready, candidate, continueAfter=True, connectionId="llm")

    def adopt():
        return config_data(config_command(ready, "post", "/adoption", **adoption_body), 200)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(adopt)
        try:
            assert initial_arrived.wait(10)
            current = read(ready, ready.config_path + "/current")
            token = current["currentToken"]
            retry = config_data(
                ready.api.post(
                    ready.bases["api"] + "/stages/interface_extract/candidate-run",
                    headers=ready.headers,
                    json={
                        "requestId": str(uuid4()),
                        "connectionId": "llm",
                        "continuationRetry": {"expectedAttemptId": None},
                        "requiredCurrentSource": {
                            "chainKind": "api",
                            "stage": "interface_config",
                            "sourceKind": "current",
                            "expectedCurrentToken": token,
                        },
                    },
                ),
                200,
            )
            claim = match_worker_claim(ready)
            assert claim["attemptId"] == retry["attemptId"]
            worker_event(ready, claim, "started")
            worker_event(
                ready,
                claim,
                "progress",
                patch=True,
                currentStage="interface_extract",
                stageStatus="waiting_review",
                configJson={"apiExtraction": {"orders": {"method": "POST", "path": "/orders"}}},
            )
        finally:
            let_initial_dispatch.set()
        adopted = future.result(timeout=10)
    assert adopted["contentToken"] == token and not adopted["replayed"]
    assert adopted["continuationAttemptId"] == retry["attemptId"]
    assert (
        read(ready, ready.config_path + "/continuation")["continuation"]["attemptId"]
        == retry["attemptId"]
    )
    assert adopt()["continuationAttemptId"] == retry["attemptId"]
    match_worker_claim(ready, status=204)


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_unified_delayed_continuation_retry_keeps_automatic_attempt(config_ready, monkeypatch):
    ready = config_ready
    candidate = config_view(
        ready,
        config_command(
            ready, "post", "/candidates", requestId=str(uuid4()), interfaceIds=["orders-create"]
        ),
        201,
    )
    auto_arrived, release_auto = Event(), Event()
    retry_arrived, release_retry = Event(), Event()
    retry_id = uuid4()
    original_run = CandidateDispatchApplication.run

    async def pause_dispatch(self, **kwargs):
        if kwargs.get("continuation_candidate_id"):
            auto_arrived.set()
            assert await asyncio.to_thread(release_auto.wait, 15)
        elif kwargs["request"].request_id == retry_id:
            retry_arrived.set()
            assert await asyncio.to_thread(release_retry.wait, 15)
        return await original_run(self, **kwargs)

    monkeypatch.setattr(CandidateDispatchApplication, "run", pause_dispatch)
    adoption_body = config_review_body(ready, candidate, continueAfter=True, connectionId="llm")

    def adopt():
        return config_data(config_command(ready, "post", "/adoption", **adoption_body), 200)

    def extract(body):
        return ready.api.post(
            ready.bases["api"] + "/stages/interface_extract/candidate-run",
            headers=ready.headers,
            json=body,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        initial = pool.submit(adopt)
        try:
            assert auto_arrived.wait(10)
            observed = read(ready, ready.config_path + "/continuation")["continuation"]
            assert observed["errorCode"] == "continuation_not_queued"
            assert observed["attemptId"] is None
            run_body = {
                "connectionId": "llm",
                "requiredCurrentSource": {
                    "chainKind": "api",
                    "stage": "interface_config",
                    "sourceKind": "current",
                    "expectedCurrentToken": observed["contentToken"],
                },
            }
            delayed = pool.submit(
                extract,
                {
                    **run_body,
                    "requestId": str(retry_id),
                    "continuationRetry": {"expectedAttemptId": None},
                },
            )
            assert retry_arrived.wait(10)
            release_auto.set()
            original_attempt_id = initial.result(timeout=10)["continuationAttemptId"]
            claim = match_worker_claim(ready)
            assert claim["attemptId"] == original_attempt_id
            worker_event(ready, claim, "started")
            worker_event(
                ready,
                claim,
                "progress",
                patch=True,
                currentStage="interface_extract",
                stageStatus="waiting_review",
                configJson={"apiExtraction": {"orders": {"method": "POST", "path": "/orders"}}},
            )
        finally:
            release_auto.set()
            release_retry.set()
        conflict = config_data(delayed.result(timeout=10), 409)
    assert conflict == {"reason": "continuation_changed", "attemptId": original_attempt_id}
    assert read(ready, ready.config_path + "/continuation")["continuation"]["attemptId"] == (
        original_attempt_id
    )
    assert adopt()["continuationAttemptId"] == original_attempt_id
    match_worker_claim(ready, status=204)

    observed_success = {"expectedAttemptId": original_attempt_id}
    assert (
        config_data(extract({**run_body, "continuationRetry": observed_success}), 409) == conflict
    )
    assert extract({**run_body, "continuationRetry": {}}).status_code == 400
    assert (
        extract(
            {"connectionId": "llm", "continuationRetry": {"expectedAttemptId": None}}
        ).status_code
        == 400
    )
    new_run = config_data(extract({**run_body, "requestId": str(uuid4())}), 200)
    assert new_run["attemptId"] != original_attempt_id and not new_run["replayed"]
    assert match_worker_claim(ready)["attemptId"] == new_run["attemptId"]


def test_unified_sqlite_continuation_observes_state_under_write_lock(config_ready, monkeypatch):
    ready = config_ready
    candidate = config_view(
        ready,
        config_command(
            ready, "post", "/candidates", requestId=str(uuid4()), interfaceIds=["orders-create"]
        ),
        201,
    )
    original_continuation = api_interface_config.ApiInterfaceConfig.continuation

    async def check_write_lock(self, candidate_id, content_token):
        async with ready.api.app.state.test_sessions() as rival:
            await rival.execute(sa.text("PRAGMA busy_timeout = 0"))
            try:
                with pytest.raises(sa.exc.OperationalError, match="database is locked"):
                    await rival.execute(sa.text("BEGIN IMMEDIATE"))
            finally:
                await rival.execute(sa.text("PRAGMA busy_timeout = 5000"))
        return await original_continuation(self, candidate_id, content_token)

    monkeypatch.setattr(api_interface_config.ApiInterfaceConfig, "continuation", check_write_lock)
    adoption = config_data(
        config_command(
            ready,
            "post",
            "/adoption",
            **config_review_body(ready, candidate, continueAfter=True, connectionId="llm"),
        ),
        200,
    )
    assert match_worker_claim(ready)["attemptId"] == adoption["continuationAttemptId"]


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_perf_candidate_flow(config_ready):
    w = config_ready
    candidate = config_view(
        w,
        config_command(
            w, "post", "/candidates", requestId=str(uuid4()), interfaceIds=["orders-create"]
        ),
        201,
    )
    w.bases["perf"] = f"/v1/requirements/{w.rid}/generation/perf"
    resp = w.api.post(
        f"/v1/requirements/{w.rid}/design/perf/configuration", headers=w.headers, json={}
    )
    assert resp.status_code == 200, resp.text
    chain = read(w, w.bases["perf"])
    assert len(chain["stages"]) == 3
    assert chain["stages"][0]["upstreamStages"] == ["extracting_text", "interface_config"]
    blocked = w.api.post(
        w.bases["perf"] + "/stages/perf_scenarios/candidate-run",
        headers=w.headers,
        json={"requestId": str(uuid4()), "connectionId": "llm"},
    )
    assert config_data(blocked, 400)["reason"] == "pending_upstream"
    config_data(config_command(w, "post", "/adoption", **config_review_body(w, candidate)), 200)
    scenario = dict(
        id="order",
        name="下单",
        priority="P0",
        interfaceIds=["orders-create"],
        evidence=[dict(kind="interface", sourceRef="orders-create", fact="创建订单")],
        hypothesis="库存竞争",
        experiment="隔离环境",
        observations=["P95"],
        dataNeeds=[],
        risks=["写入"],
    )
    plan = dict(
        id="base",
        name="基准",
        scenarioIds=["order"],
        load=dict(model="vus", vus=1, durationSec=2),
        origins={"/load": dict(origin="suggestion", basis="基准")},
        targets=[],
        stopConditions=[],
        datasets=[],
    )
    step = dict(
        interfaceId="orders-create",
        name="订单",
        path="/orders",
        headers={},
        contentType="none",
        body=None,
        expectedStatuses=[200],
        checks=[],
        extract=[],
        onFailure="abort_iteration",
        thinkTimeMs=0,
    )
    case = dict(planId="base", name="基准", chains=[dict(scenarioId="order", steps=[step])])
    for key, artifact, field in (
        ("scenarios", scenario, "perfScenarios"),
        ("plans", plan, "perfPlans"),
        ("cases", case, None),
    ):
        stage = "perf_" + key
        launch(w, "perf", stage)
        claim = match_worker_claim(w)
        assert claim["taskType"] == "perf_case_generate"
        cfg = json.loads(claim["configJson"])
        assert cfg["perfInput"]["schemaVersion"].startswith("perf_")
        if key != "plans":
            api = cfg["perfInput"]["interfaces"][0]
            assert api["interfaceId"] == api["configKey"] == "orders-create"
            assert api["fullPath"] == "/orders"
            assert "bodyType" in api["config"]
        assert "apiExtraction" not in cfg
        worker_event(w, claim, "started")
        output = {"schemaVersion": stage + "/1.0", key: [artifact], "gaps": []}
        if field:
            worker_event(
                w,
                claim,
                "progress",
                patch=True,
                currentStage=stage,
                stageStatus="waiting_review",
                configJson={**cfg, field: output},
            )
        else:
            worker_event(
                w,
                claim,
                "completed",
                status="success",
                resultYaml=json.dumps(output),
                configJson=cfg,
            )
        url = w.bases["perf"] + "/stages/" + stage
        token = adopt(w, read(w, url + "/candidates")["items"][0], "perf", stage)
        assessment = read(w, url + "/current")["perfReview"]
        assert assessment["interfaces"][0]["status"] == (
            "直接请求" if key == "cases" else "场景关联"
        )
    suite = w.api.post(
        f"/v1/projects/{w.pid}/perf-suites", headers=w.headers, json={"name": "性能测试"}
    ).json()["data"]["suiteId"]
    body = {"targetId": suite, "expectedCurrentToken": token}
    preview = w.api.post(url + "/current/import-preview", headers=w.headers, json=body)
    assert preview.status_code == 200, preview.text
    data = preview.json()["data"]
    body.update(
        expectedLineageHash=data["fullLineageHash"],
        previewToken=data["previewToken"],
        requestId=str(uuid4()),
    )
    for replay in (False, True):
        resp = w.api.post(url + "/current/import", headers=w.headers, json=body)
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"]["replayed"] is replay
    assert len(read(w, "/v1/perf-suites/" + suite)["cases"]) == 1


def test_agent_candidate_read_scopes_and_current_pointer(workflow, monkeypatch):
    from unittest.mock import AsyncMock

    from testing_agent.services import generation_candidate_queries as queries

    w = workflow
    w.api.app.state.settings = replace(w.api.app.state.settings, agent_origin="https://studio.test")
    branch = trial_points(w)
    point = branch.points
    base = f"/v1/agent/requirements/{w.rid}/generation"
    stage = base + "/function/stages/case_names"
    detail = stage + "/candidates/" + point["candidateId"]

    def grant(scope):
        body = {
            "name": "read-test",
            "pairs": [{"projectId": w.pid, "operation": scope}],
            "expiresAt": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        }
        res = w.api.post("/v1/agent-hub/pats", headers=w.headers, json=body)
        assert res.status_code == 200
        return {"Authorization": "Bearer " + res.json()["data"]["pat"]}

    meta, content = grant("generation:read"), grant("candidate:read")
    assert w.api.get(detail, headers=meta).status_code == 404
    assert w.api.get(base, headers=content).status_code == 404
    graph = read(w, base, headers=meta)
    node = next(s for s in graph["stages"] if s["stage"] == "case_names")
    assert node["state"] == "draft" and node["requiredStages"] == ["requirement_analysis"]
    assert node["continuationStage"] == "detailed_cases"
    assert read(w, stage, headers=meta)["currentCandidateId"] is None
    summary = read(w, stage + "/candidates?pageSize=1", headers=meta)
    assert summary["total"] == 1
    assert "content" not in summary["items"][0]
    browser_check = AsyncMock(wraps=queries.browser_check)
    monkeypatch.setattr(queries, "browser_check", browser_check)
    value = read(w, detail, headers=content)
    browser_check.assert_not_awaited()
    expected = read(w, detail.replace("/v1/agent/", "/v1/"))
    browser_check.assert_awaited_once()
    assert "agentCheck" not in value and "perfReview" not in value
    assert value["content"] == expected["content"] and not value["isCurrent"]
    assert value["basisSources"] and "candidateToken" not in value
    assert "materialContent" not in value and "createdBy" not in value
    assert (
        w.api.get(detail.replace("case_names", "detailed_cases"), headers=content).status_code
        == 404
    )
    other = requirement(w.api, w.headers, project(w.api, w.headers, "not granted"))
    assert w.api.get(base.replace(w.rid, other), headers=meta).status_code == 404
    assert w.api.get(detail.replace(w.rid, other), headers=content).status_code == 404
    assert w.api.get(stage + "/candidates?pageSize=101", headers=meta).status_code == 400
    adopt(w, point, "function", "case_names")
    assert read(w, stage, headers=meta)["currentCandidateId"] == point["candidateId"]
    assert read(w, detail, headers=content)["isCurrent"]
    assert imported_case_count(w) == 0


def checked_grant_order(request, *, phases=1):
    from testing_agent.repositories.agent import AgentRepository
    from testing_agent.services.generation_application_scope import GenerationApplicationScope

    grant = AgentRepository.grant
    lock = GenerationApplicationScope.lock_parents
    order = []

    async def lock_grant(repository, **kwargs):
        row = await grant(repository, **kwargs)
        order.append("grant")
        return row

    async def parents(scope, *args):
        order.append("parents")
        return await lock(scope, *args)

    with (
        patch.object(AgentRepository, "grant", lock_grant),
        patch.object(GenerationApplicationScope, "lock_parents", parents),
    ):
        result = request()
    assert order == ["grant"] + ["grant", "parents"] * phases
    return result


def revoke_during_preparation(w, module, headers, request):
    from testing_agent.models.agent import AgentGrant
    from testing_agent.services.agent_access import digest

    prepare = module.prepare_requirement_document

    async def revoke(*args, **kwargs):
        async with w.api.app.state.test_sessions() as session:
            token = headers["Authorization"].removeprefix("Bearer ")
            grant = await session.scalar(
                sa.select(AgentGrant).where(AgentGrant.digest == digest(token))
            )
            grant.revoked_at = datetime.now(UTC)
            await session.commit()
        return await prepare(*args, **kwargs)

    with patch.object(module, "prepare_requirement_document", revoke):
        assert request().status_code == 401


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_agent_platform_generation_grant_ownership(workflow):
    w = workflow
    w.api.app.state.settings = replace(w.api.app.state.settings, agent_origin="https://studio.test")
    stage = f"/v1/agent/requirements/{w.rid}/generation/requirement_analysis/stages/extracting_text"
    models = f"/v1/agent/projects/{w.pid}/generation/models"

    def grant(*actions):
        body = {
            "name": "platform-test",
            "pairs": [{"projectId": w.pid, "operation": "generation:" + a} for a in actions],
            "expiresAt": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        }
        res = w.api.post("/v1/agent-hub/pats", headers=w.headers, json=body)
        assert res.status_code == 200, res.text
        return {"Authorization": "Bearer " + res.json()["data"]["pat"]}

    owner, other = (grant("read", "run", "cancel") for _ in range(2))
    reader = grant("read")
    assert w.api.get(models, headers=reader).status_code == 404
    item = read(w, models, headers=owner)["items"][0]
    assert set(item) == {"connectionId", "name"} and item["connectionId"] == "llm"
    body = {"requestId": str(uuid4()), "connectionId": "llm"}

    def run(headers):
        return w.api.post(stage + "/runs", headers=headers, json=body)

    assert run(reader).status_code == 404
    from testing_agent.services import generation_dispatch_application

    revoked = grant("read", "run")
    revoke_during_preparation(w, generation_dispatch_application, revoked, partial(run, revoked))
    assert read(w, stage, headers=owner)["activeRunId"] is None
    first = checked_grant_order(lambda: run(owner), phases=2)
    assert first.status_code == 200, first.text
    result = first.json()["data"]
    assert not result["replayed"]
    assert run(owner).json()["data"] == {**result, "replayed": True}
    assert run(other).status_code == 404
    url = "/v1/agent/generation/runs/" + result["attemptId"]
    assert read(w, url, headers=owner)["status"] == "pending"
    assert w.api.get(url, headers=other).status_code == 404
    w.worker_headers = {"X-Worker-Token": w.api.app.state.settings.worker_key}
    claim = match_worker_claim(w)
    assert claim["attemptId"] == result["attemptId"]
    worker_event(w, claim, "started")
    assert read(w, url, headers=owner)["status"] == "running"
    for headers in (reader, other):
        assert w.api.post(url + "/cancel", headers=headers, json={}).status_code == 404
    for _ in range(2):
        canceled = w.api.post(url + "/cancel", headers=owner, json={})
        assert canceled.json()["data"]["status"] == "canceled", canceled.text
    worker_event(
        w, claim, "completed", status="success", resultYaml=json.dumps(material_artifact())
    )
    assert read(w, stage + "/candidates", headers=owner)["total"] == 0
    assert read(w, url, headers=owner)["status"] == "canceled"
    assert read(w, stage, headers=owner)["activeRunId"] is None
    body["requestId"] = str(uuid4())
    failed = run(owner).json()["data"]
    claim = match_worker_claim(w)
    worker_event(w, claim, "started")
    worker_event(w, claim, "completed", status="failed", errorMessage="worker-only secret")
    status = read(w, "/v1/agent/generation/runs/" + failed["attemptId"], headers=owner)
    assert status["failureReason"] == "generation_failed" and "secret" not in str(status)
    body["requestId"] = str(uuid4())
    result = run(owner).json()["data"]
    candidate = complete(
        w, "requirement_analysis", "extracting_text", body, result, material_artifact()
    )
    url = "/v1/agent/generation/runs/" + result["attemptId"]
    data = read(w, url, headers=owner)
    assert data["status"] == "success" and data["candidateId"] == candidate["candidateId"]
    assert "content" not in data and read(w, stage, headers=owner)["currentCandidateId"] is None
    assert w.api.post(url + "/cancel", headers=owner, json={}).status_code == 409

    browser_body, browser_result = launch(w, "requirement_analysis", "extracting_text")
    body.update(requestId=browser_body["requestId"])
    assert run(owner).status_code == 404
    foreign = "/v1/agent/generation/runs/" + browser_result["attemptId"]
    assert w.api.post(foreign + "/cancel", headers=owner, json={}).status_code == 404


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_agent_external_function_stages(workflow):
    from testing_agent.models.worker_task import WorkerTask

    w = workflow
    w.api.app.state.settings = replace(w.api.app.state.settings, agent_origin="https://studio.test")
    req, run = launch(w, "requirement_analysis", "extracting_text")
    material = complete(w, "requirement_analysis", "extracting_text", req, run, material_artifact())
    adopt(w, material, "requirement_analysis", "extracting_text")

    async def count(session):
        return await session.scalar(sa.select(sa.func.count()).select_from(WorkerTask))

    before = run_in_app(w, count)

    def grant(*additional):
        actions = ["generation:read", "requirement:read", "candidate:read", *additional]
        body = {
            "name": "test",
            "pairs": [{"projectId": w.pid, "operation": a} for a in actions],
            "expiresAt": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        }
        res = w.api.post("/v1/agent-hub/pats", headers=w.headers, json=body)
        return {"Authorization": "Bearer " + res.json()["data"]["pat"]}

    owner = grant("generation:external", "case:read")
    reader = grant("case:read")
    limited = grant("generation:external")
    case = dict(
        case_id="T1",
        case_module="保存",
        case_title="保存后展示结果",
        case_type="功能测试",
        priority="2",
        precondition=[],
        test_steps=["保存"],
        expected_results=["展示结果"],
        sourcePoints=[dict(stage="case_names", pointId="tp-1")],
    )
    evidence = dict(
        caseId="T1",
        step=1,
        action="保存",
        expected="展示结果",
    )
    mapped = dict(
        assertionId="tp-1.a1",
        pointId="tp-1",
        check="展示结果",
        materialBlockIds=["B1"],
        status="mapped",
        evidence=[evidence],
    )
    for stage, artifact in [
        ("requirement_analysis", scope_artifact()),
        ("case_names", points_artifact()),
        ("detailed_cases", dict(cases=[case], assertionEvidence=[mapped])),
    ]:
        base = f"/v1/agent/requirements/{w.rid}/generation/function/stages/{stage}"
        url = base + "/external"
        assert w.api.get(url, headers=reader).status_code == 404
        if stage == "detailed_cases":
            assert w.api.get(url, headers=limited).status_code == 404
        if stage == "case_names":
            stale = read(w, url, headers=owner)
            analysis_url = base.replace("case_names", "requirement_analysis")
            new_analysis = read(w, analysis_url + "/external", headers=owner)
            new_body = {
                "attemptId": new_analysis["attemptId"],
                "content": json.dumps(scope_artifact("保存后重新展示结果")),
            }
            updated = w.api.post(analysis_url + "/external", headers=owner, json=new_body)
            assert updated.status_code == 200, updated.text
            cid = updated.json()["data"]["candidateId"]
            rows = read(w, w.bases["function"] + "/stages/requirement_analysis/candidates")["items"]
            adopt(
                w,
                next(row for row in rows if row["candidateId"] == cid),
                "function",
                "requirement_analysis",
            )
            old_body = {"attemptId": stale["attemptId"], "content": json.dumps(artifact)}
            assert w.api.post(url, headers=owner, json=old_body).status_code == 409
        packet = read(w, url, headers=owner)
        assert json.loads(packet["inputs"])["material"]["materialBlocks"]
        assert packet["instructions"] and json.loads(packet["outputSchema"])["required"]

        def submit(data, headers=owner, url=url, packet=packet):
            return w.api.post(
                url,
                headers=headers,
                json={"attemptId": packet["attemptId"], "content": json.dumps(data)},
            )

        assert submit(artifact, reader).status_code == 404
        assert submit(artifact, limited).status_code in (404, 409)
        assert submit({}).status_code == 400
        duplicate = {"attemptId": packet["attemptId"], "content": '{"key":1,"key":2}'}
        assert w.api.post(url, headers=owner, json=duplicate).status_code == 400
        if stage == "case_names":
            assert submit(dict(artifact, reviewStatus="independent_reviewed")).status_code == 400
            bad = deepcopy(artifact)
            bad["testPoints"][0]["materialBlockIds"].append("unknown")
            invalid = submit(bad)
            assert invalid.status_code == 400
            assert invalid.json()["message"] == "source_or_content:testPoints.0.materialBlockIds"
        if stage == "detailed_cases":
            for invalid_cases in [
                [case, case],
                [dict(case, expected_results=[])],
                [dict(case, sourcePoints=[dict(stage="case_names", pointId="unknown")])],
            ]:
                assert submit(dict(artifact, cases=invalid_cases)).status_code == 400
            for bad_link in [dict(evidence, step=2), dict(evidence, expected="旧结果")]:
                invalid_map = dict(mapped, evidence=[bad_link])
                assert submit(dict(artifact, assertionEvidence=[invalid_map])).status_code == 400
        assert read(w, base + "/candidates", headers=owner)["total"] == 0
        if stage == "requirement_analysis":
            from testing_agent.services import agent_external_generation

            revoked = grant("generation:external", "case:read")
            revoked_packet = read(w, url, headers=revoked)
            revoke_during_preparation(
                w,
                agent_external_generation,
                revoked,
                partial(submit, artifact, headers=revoked, packet=revoked_packet),
            )
        assert read(w, base + "/candidates", headers=owner)["total"] == 0
        result = checked_grant_order(partial(submit, artifact))
        assert result.status_code == 200, result.text
        receipt = result.json()["data"]
        assert not receipt["replayed"]
        assert submit(artifact).json()["data"] == {**receipt, "replayed": True}
        assert submit({}).status_code == 409
        assert read(w, base, headers=owner)["currentCandidateId"] is None
        listing = read(w, w.bases["function"] + "/stages/" + stage + "/candidates")
        assert (
            listing["total"] == 1 and listing["items"][0]["candidateId"] == receipt["candidateId"]
        )
        if stage != "detailed_cases":
            adopt(w, listing["items"][0], "function", stage)
    assert run_in_app(w, count) == before
    assert imported_case_count(w) == 0


@pytest.mark.parametrize(
    "api", ["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)], indirect=True
)
def test_agent_review_loop(workflow):
    w = workflow
    w.api.app.state.settings = replace(w.api.app.state.settings, agent_origin="https://studio.test")
    req, run = launch(w, "requirement_analysis", "extracting_text")
    mat = complete(w, "requirement_analysis", "extracting_text", req, run, material_artifact())
    adopt(w, mat, "requirement_analysis", "extracting_text")

    def grant(*scopes):
        actions = ["requirement:read", "generation:read", "candidate:read", *scopes]
        body = dict(
            name="review",
            pairs=[dict(projectId=w.pid, operation=a) for a in actions],
            expiresAt=(datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        )
        return {
            "Authorization": "Bearer "
            + w.api.post("/v1/agent-hub/pats", headers=w.headers, json=body).json()["data"]["pat"]
        }

    owner = grant("generation:external", "generation:self-check")
    reviewer = grant("generation:self-check")
    old = grant("generation:external")
    base = f"/v1/agent/requirements/{w.rid}/generation/function/stages/requirement_analysis"
    ext = base + "/external"
    packet = read(w, ext, headers=owner)
    first = dict(attemptId=packet["attemptId"], content=json.dumps(scope_artifact()))
    cid = w.api.post(ext, headers=owner, json=first).json()["data"]["candidateId"]
    report = dict(summary="核对范围", suggestion="修订措辞", questions=[])
    question = dict(
        id="Q1", question="使用哪种表述？", location="TO1", critical=True, route="current"
    )
    ans = dict(id="Q1", source="user_relay", answer="用保存结果", evidence="对话原话")
    for depth in range(4):
        detail = base + "/candidates/" + cid
        candidate = read(w, detail, headers=owner)
        url = detail + "/snapshots/" + candidate["snapshotId"] + "/review"
        rev = url + "/revision"
        assert w.api.get(url, headers=old).status_code == 404
        assert (
            w.api.get(url.replace(candidate["snapshotId"], "stale"), headers=owner).status_code
            == 404
        )
        initial = read(w, url, headers=reviewer)
        assert initial["state"] == "unchecked" and initial["round"] == depth
        assert w.api.get(rev, headers=owner).status_code == 409

        def post(data, url=url):
            return w.api.post(url, headers=reviewer, json=dict(content=json.dumps(data)))

        if depth == 0:
            assert post(dict(report, independent=True)).status_code == 400
            body = dict(
                report,
                questions=[question, dict(question, id="Q2", question="依据？", critical=False)],
            )
            for _ in range(2):
                assert post(body).json()["data"]["state"] == "ask_user"
            assert post(report).status_code == 409
            assert post(dict(answers=[dict(ans, source="inference")])).status_code == 409
            assert w.api.get(rev, headers=owner).status_code == 409
            assert post(dict(answers=[ans])).json()["data"]["state"] == "investigate"
            assert post(dict(answers=[dict(ans, answer="改写")])).status_code == 409
            doc = dict(ans, id="Q2", source="document", evidence="B1")
            state = post(dict(answers=[doc])).json()["data"]
            assert read(w, detail.replace("/agent/", "/"))["agentCheck"] == state
        else:
            state = post(report).json()["data"]
        if depth == 3:
            assert state["state"] == "limit"
            assert w.api.get(rev, headers=owner).status_code == 409
            break
        assert state["state"] == "ready"
        assert w.api.get(rev, headers=reviewer).status_code == 404
        response = w.api.get(rev, headers=owner)
        assert response.status_code == 200, response.text
        packet = response.json()["data"]
        revision = json.loads(packet["inputs"])["revision"]
        assert revision["parent"] == candidate["content"] and revision["check"] == state
        raw = dict(attemptId=packet["attemptId"], content=candidate["content"])
        assert w.api.post(rev, headers=owner, json=raw).status_code == 409
        raw["content"] = json.dumps(scope_artifact("保存结果" + str(depth)))
        result = w.api.post(rev, headers=owner, json=raw)
        assert result.status_code == 200, result.text
        receipt = result.json()["data"]
        assert w.api.post(rev, headers=owner, json=raw).json()["data"] == dict(
            receipt, replayed=True
        )
        assert w.api.post(ext, headers=owner, json=raw).status_code == 404
        assert w.api.get(rev, headers=owner).status_code == 409
        assert read(w, detail, headers=owner)["content"] == candidate["content"]
        cid = receipt["candidateId"]
        assert read(w, url, headers=owner)["childId"] == cid
    assert read(w, base + "/candidates", headers=owner)["total"] == 4
    assert read(w, base, headers=owner)["currentCandidateId"] is None
    assert imported_case_count(w) == 0


def test_agent_goal_plan_stops_and_resumes(workflow):
    from testing_agent.models.worker_task import WorkerTask

    w = workflow
    w.api.app.state.settings = replace(w.api.app.state.settings, agent_origin="https://studio.test")
    grant = dict(
        name="plan",
        pairs=[dict(projectId=w.pid, operation="generation:read")],
        expiresAt=(datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    )
    token = w.api.post("/v1/agent-hub/pats", headers=w.headers, json=grant).json()["data"]["pat"]
    headers = {"Authorization": "Bearer " + token}
    base = f"/v1/agent/requirements/{w.rid}/generation/plans/"

    def plan(goal="case_names"):
        return read(w, base + goal, headers=headers)

    def actions(data):
        return [(s["stage"], s["action"]) for s in data["steps"]]

    async def count(session):
        return await session.scalar(sa.select(sa.func.count()).select_from(WorkerTask))

    initial = plan()
    assert initial["nextStage"] == "extracting_text"
    assert actions(initial) == [
        ("extracting_text", "generate"),
        ("requirement_analysis", "blocked"),
        ("case_names", "blocked"),
    ]
    assert actions(plan("detailed_cases"))[-1] == ("detailed_cases", "blocked")
    assert run_in_app(w, count) == 0
    for kind, stage, artifact in [
        ("requirement_analysis", "extracting_text", material_artifact()),
        ("function", "requirement_analysis", scope_artifact()),
        ("function", "case_names", points_artifact()),
    ]:
        assert plan()["nextStage"] == stage
        body, receipt = launch(w, kind, stage)
        running = plan()["steps"][0]
        assert running["action"] == "wait" and running["activeAttemptId"] == receipt["attemptId"]
        result = complete(w, kind, stage, body, receipt, artifact)
        draft = plan()
        assert draft["nextStage"] == stage and actions(draft)[0] == (stage, "inspect")
        assert draft["steps"][0]["availableCount"] == 1 and "content" not in draft["steps"][0]
        adopt(w, result, kind, stage)
        if stage == "extracting_text":
            assert actions(plan())[0] == (stage, "reuse")
        else:
            current = plan(stage)
            assert current["nextStage"] is None
            assert current["steps"][0]["currentCandidateId"] == result["candidateId"]
    assert actions(plan()) == [("case_names", "reuse")]
    assert actions(plan("case_names?regenerate=true")) == [
        ("requirement_analysis", "reuse"),
        ("case_names", "generate"),
    ]
    cases = plan("detailed_cases")
    assert actions(cases) == [
        ("requirement_analysis", "reuse"),
        ("case_names", "reuse"),
        ("detailed_cases", "generate"),
    ]
    assert cases["nextStage"] == "detailed_cases"
    assert cases["steps"][-1]["optionalStages"] == ["historical_test_case_verification"]
    assert run_in_app(w, count) == 3
    assert imported_case_count(w) == 0


@pytest.mark.parametrize("partial", [False, True])
def test_review_draft_resume(workflow, partial):
    from testing_agent.schemas.workers import WorkerTaskEventRequest
    from testing_agent.services.stage_storage.worker_events import apply_stage_completion

    branch = trial_points(workflow)
    selections = [
        source(branch.analysis, "function", "requirement_analysis"),
        source(branch.points, "function", "case_names"),
    ]
    req, run = launch(workflow, "function", "detailed_cases", selections)
    url = f"{workflow.bases['function']}/stages/detailed_cases"
    identifier = run["attemptId"]
    target = dict(id="P1", module="登录", pointRefs=[{"stage": "case_names", "pointId": "P1"}])
    row = dict(
        case_id=str(uuid4()),
        case_module="登录",
        case_title="登录成功",
        case_type="功能测试",
        priority="2",
        precondition=[],
        test_steps=["1. 登录"],
        expected_results=["1. 成功"],
        generationTargetId="P1",
        sourcePoints=target["pointRefs"],
    )
    draft = dict(
        version=1,
        partial=partial,
        cases=[row],
        targets=[target, dict(target, id="P2")] if partial else [target],
        activeTargets=[target],
        findings=[],
        pendingTestPoints=[],
        effectiveDecisions=[],
    )

    async def fail(session):
        attempt = await session.get(AiGenerationAttempt, identifier)
        snapshot = attempt.input_snapshot_json
        task = await session.scalar(
            sa.select(WorkerTask).where(WorkerTask.task_id == req["requestId"])
        )
        await StageWorkerTransitions(session).started(attempt.stage_id, identifier, task.task_id)
        await apply_stage_completion(
            session,
            task,
            stage_id=attempt.stage_id,
            attempt_id=identifier,
            kind="function",
            stage="detailed_cases",
            source=snapshot["source"],
            frozen_config=snapshot["config"],
            body=WorkerTaskEventRequest(
                workerId="worker",
                status="failed",
                errorMessage="review timeout",
                resultYaml=json.dumps(draft),
                resultSummaryJson='{"reviewDraft":true}',
            ),
        )
        await session.commit()

    run_in_app(workflow, fail)
    assert not read(workflow, url + "/candidates")["items"]
    preview = read(workflow, url + "/review-drafts/" + identifier)
    assert preview["partial"] == partial
    assert preview["cases"] == [row]
    assert preview["attemptId"] == identifier
    assert [s["candidateId"] for s in preview["sourceSelections"]] == [
        s["candidateId"] for s in selections
    ]
    body = {**req, "resumeReviewId": identifier, "requestId": str(uuid4())}

    def submit(payload):
        return workflow.api.post(url + "/candidate-run", headers=workflow.headers, json=payload)

    assert submit({**body, "instruction": "changed"}).status_code == 400
    assert submit({**body, "configJson": {"reviewDraft": draft}}).status_code == 400
    response = submit(body)
    assert response.status_code == 200, response.text
    second = response.json()["data"]
    assert attempt_snapshot(workflow, second)["reviewDraft"] == draft
    assert submit(body).json()["data"]["replayed"]
    assert not read(workflow, url + "/candidates")["items"]

    candidate = complete(workflow, "function", "detailed_cases", body, second, CASES_YAML, "yaml")

    async def check_isolation(session):
        from testing_agent.services.stage_storage.run_view import direct_attempt_view

        attempt = await session.get(AiGenerationAttempt, identifier)
        stage = await session.get(AiGenerationStage, attempt.stage_id)
        view = await direct_attempt_view(session, stage.task_id, identifier)
        assert not view["resultYaml"]
        stored = await session.get(AiGenerationCandidate, candidate["candidateId"])
        assert "reviewDraft" not in stored.source_snapshot_json

    run_in_app(workflow, check_isolation)
    assert attempt_snapshot(workflow, second)["reviewDraft"] == draft
