import asyncio
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import text
from support.deletion import MemoryResourceDeletion
from support.function_case_library import make_requirement, make_sprint
from support.mysql_initialization import mysql as mysql
from support.mysql_initialization import wait_for_lock_wait
from support.project_api import account, project
from support.project_api import concurrency_api as concurrency_api

from testing_agent.api.deps_projects import build_project_service, get_requirement_service
from testing_agent.app import create_app
from testing_agent.core.config import get_settings
from testing_agent.core.errors import AppError
from testing_agent.repositories.project_access import ProjectAccessRepository
from testing_agent.repositories.requirement import RequirementRepository
from testing_agent.schemas.requirement import CreateRequirementRequest, UpdateRequirementRequest
from testing_agent.services.requirement import RequirementService


class FakeRequirementRepository:
    def __init__(self):
        self.session = None
        self.requirement = None
        self.existing = None
        self.restored = None

    async def get_active_by_sprint_and_name(self, sprint_id, name):
        if self.existing is not None:
            return self.existing
        return None

    async def get_by_sprint_and_name_unscoped(self, sprint_id, name):
        return self.existing

    async def get_active_by_id(self, requirement_id):
        return self.requirement

    async def get_for_update(self, requirement_id):
        return self.requirement

    def add(self, requirement):
        self.requirement = requirement

    def restore(self, requirement):
        self.restored = requirement
        self.requirement = requirement

    async def commit(self):
        return None

    async def refresh(self, requirement):
        return None

    async def hard_delete(self, requirement):
        self.requirement = None
        self.existing = None


@pytest.mark.parametrize("concurrency_api", ["mysql"], indirect=True)
@pytest.mark.parametrize("permission_change", ["remove", "demote"])
def test_mysql_requirement_patch_rechecks_access_after_waiting(concurrency_api, permission_change):
    api = concurrency_api
    owner_user, owner = account(api, "requirement-owner")
    member_user, _ = account(api, "requirement-member")
    owner_id, member_id = owner_user["userId"], member_user["userId"]
    project_id = project(api, owner)
    assert (
        api.post(
            f"/v1/projects/{project_id}/members",
            headers=owner,
            json={"name": "requirement-member", "role": "member"},
        ).status_code
        == 200
    )
    sprint_id = make_sprint(api, owner, project_id)
    requirement_id = make_requirement(api, owner, sprint_id)
    url = f"/v1/requirements/{requirement_id}"
    before = api.get(url, headers=owner).json()["data"]

    async def race():
        sessions = api.app.state.test_sessions
        async with sessions() as change, sessions() as writer, sessions() as observer:
            service = get_requirement_service(writer, get_settings())
            # Anchor the request's REPEATABLE READ view while the member can still write.
            await service.get_accessible_entity(member_id, requirement_id, action="write")
            blocker_id = await change.scalar(text("SELECT CONNECTION_ID()"))
            await ProjectAccessRepository(change).project(project_id, lock=True)
            await RequirementRepository(change).get_for_update(requirement_id)

            async def patch():
                with pytest.raises(AppError) as exc:
                    await service.update(
                        member_id,
                        requirement_id,
                        UpdateRequirementRequest(name="stale edit", documentType="word"),
                    )
                assert exc.value.http_code == 403

            async with asyncio.timeout(10), asyncio.TaskGroup() as group:
                group.create_task(patch())
                await wait_for_lock_wait(observer, blocked_by=blocker_id)
                projects = build_project_service(change)
                if permission_change == "remove":
                    await projects.remove_member(owner_id, project_id, member_id)
                else:
                    await projects.change_member(owner_id, project_id, member_id, "viewer")

    asyncio.run(race())
    after = api.get(url, headers=owner).json()["data"]
    assert (after["name"], after["documentType"]) == (before["name"], before["documentType"])


class FakeSprintService:
    async def get_accessible_entity(self, user_id, sprint_id, *, action="read"):
        return SimpleNamespace(sprint_id=sprint_id, project_id="project-1")

    lock_write_access = get_accessible_entity


class FakeFiles:
    async def attach(self, user, file_id, project, resource, resource_id, *, purpose, lock_access):
        assert project == "project-1"
        return SimpleNamespace(file_id=file_id, filename="requirement.docx", sha256="hash")


@pytest.mark.asyncio
async def test_s3_source_survives_enhanced_content_update_and_hard_delete():
    repository = FakeRequirementRepository()
    service = RequirementService(
        repository,
        FakeSprintService(),
        files=FakeFiles(),
        deletion=MemoryResourceDeletion(repository),
    )
    body = CreateRequirementRequest(name="Login", documentType="word", documentFileId="file-1")
    payload = await service.create("user-1", "sprint-1", body)
    assert payload["documentContent"] == ""
    assert payload["documentFileId"] == "file-1"
    updated = await service.update(
        "user-1",
        payload["requirementId"],
        UpdateRequirementRequest(documentContent="enhanced text"),
    )
    assert updated["documentContent"] == "enhanced text"
    assert updated["documentFileId"] == "file-1"
    assert updated["documentHash"] == "hash"
    await service.delete("user-1", payload["requirementId"])
    recreated = await service.create("user-1", "sprint-1", body)
    assert recreated["requirementId"] != payload["requirementId"]


@pytest.mark.asyncio
async def test_inline_source_creation_is_rejected():
    from testing_agent.core.errors import AppError

    repository = FakeRequirementRepository()
    service = RequirementService(repository, FakeSprintService())
    with pytest.raises(AppError, match="S3"):
        await service.create(
            "user", "sprint", CreateRequirementRequest(name="r", documentContent="source")
        )
    assert repository.requirement is None


@pytest.mark.asyncio
async def test_existing_local_file_and_inline_content_are_not_download_fallbacks(tmp_path):
    from testing_agent.core.errors import AppError

    path = tmp_path / "original.txt"
    path.write_text("old source")
    repository = FakeRequirementRepository()
    repository.requirement = SimpleNamespace(
        sprint_id="sprint",
        document_file_id="",
        document_content="",
    )
    service = RequirementService(repository, FakeSprintService())
    for content in ("", "enhanced text"):
        repository.requirement.document_content = content
        with pytest.raises(AppError, match="重新上传"):
            await service.get_download("user", "requirement")
    assert path.read_text() == "old source"


def test_local_upload_routes_are_removed():
    paths = {route.path for route in create_app().routes if hasattr(route, "path")}
    assert "/v1/sprints/{sprint_id}/requirements/upload" not in paths
    assert "/v1/requirements/{requirement_id}/document" not in paths


def test_requirement_request_validates_document_types():
    with pytest.raises(ValidationError):
        CreateRequirementRequest(name="r", documentType="unsupported")
    with pytest.raises(ValidationError):
        CreateRequirementRequest(name="r", documentType="text")
    with pytest.raises(ValidationError):
        CreateRequirementRequest(name="r", documentType="txt")
    assert CreateRequirementRequest(name="r", documentType="word").document_type == "docx"
    assert CreateRequirementRequest(name="r").document_type == "richtext"
    with pytest.raises(ValidationError):
        UpdateRequirementRequest(documentType="text")


@pytest.mark.asyncio
async def test_requirement_creation_initializes_generation_before_commit():
    repository = FakeRequirementRepository()
    calls = []

    async def initialize(requirement, project_id, user_id):
        assert repository.requirement is requirement
        calls.append((requirement.requirement_id, project_id, user_id))

    service = RequirementService(
        repository, FakeSprintService(), files=FakeFiles(), initialize_generation=initialize
    )
    created = await service.create(
        "user-1",
        "sprint-1",
        CreateRequirementRequest(name="需求", documentType="word", documentFileId="file-1"),
    )
    assert calls == [(created["requirementId"], "project-1", "user-1")]


@pytest.mark.asyncio
async def test_default_generation_tasks_belong_to_new_requirement():
    from testing_agent.models.ai_generate_task import AiGenerateTask
    from testing_agent.models.generation_candidates import (
        AiGenerationStageContent,
        RequirementGenerationChain,
    )
    from testing_agent.models.requirement import Requirement
    from testing_agent.services.requirement_generation_defaults import add_default_generation_tasks

    class Session:
        def __init__(self):
            self.tasks = []

        def add(self, task):
            self.tasks.append(task)

        async def flush(self):
            pass

    session = Session()
    requirement = Requirement(
        requirement_id="req",
        sprint_id="sprint",
        name="登录",
        document_type="word",
        document_content="",
    )
    await add_default_generation_tasks(session, requirement, "project", "user")
    tasks = [item for item in session.tasks if isinstance(item, AiGenerateTask)]
    assert {task.task_type for task in tasks} == {
        "requirement_analysis",
        "functional_case_generate",
    }
    assert all(task.requirement_id == "req" and task.project_id == "project" for task in tasks)
    chains = [item for item in session.tasks if isinstance(item, RequirementGenerationChain)]
    slots = [item for item in session.tasks if isinstance(item, AiGenerationStageContent)]
    assert len(chains) == 2 and len(slots) == 7
