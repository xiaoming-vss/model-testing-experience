from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from testing_agent.core.errors import (
    ErrBadRequest,
    ErrNotFound,
)
from testing_agent.domain.ai_tasks import (
    task_type_for,
)
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.requirement import Requirement
from testing_agent.repositories.ai_generate_task import AiGenerateTaskRepository
from testing_agent.services.project_access import (
    ProjectAction,
    lock_project_access,
    require_project_access,
)


class RequirementScope(Protocol):
    @property
    def sprint_id(self) -> str: ...


class SprintScope(Protocol):
    @property
    def project_id(self) -> str: ...


class OrderScope(Protocol):
    @property
    def project_id(self) -> str: ...

    @property
    def sprint_id(self) -> str: ...


class TaskScope(RequirementScope, SprintScope, Protocol):
    @property
    def requirement_id(self) -> str: ...


ScopeResources = tuple[
    Mapping[str, RequirementScope],
    Mapping[str, SprintScope],
    Mapping[str, OrderScope],
]


class GenerationAccess:
    """Current resource scope, project actions and parent-before-child locking."""

    def __init__(self, repository: AiGenerateTaskRepository) -> None:
        self.repository = repository

    async def ensure_project_access(
        self, user_id: str, project_id: str, *, action: ProjectAction = "read"
    ) -> None:
        getter = self.repository.get_project
        if action != "read":
            # Write scopes must lock the row; a silent unlocked read would skip the lock.
            getter = self.repository.get_project_for_update
        project = await getter(project_id)
        if project is None:
            raise ErrNotFound()
        await require_project_access(self.repository.session, user_id, project, action)

    async def ensure_report_access(
        self, user_id: str, project_id: str, *, action: ProjectAction = "read"
    ) -> None:
        # Reports mutate the sprint's task, never the project. Shared locks protect
        # membership and ownership while allowing independent sprints to proceed.
        if action == "execute":
            await lock_project_access(self.repository.session, user_id, project_id, action)
        else:
            await self.ensure_project_access(user_id, project_id, action=action)

    async def ensure_sprint_access(
        self, user_id: str, sprint_id: str, *, action: ProjectAction = "read"
    ) -> None:
        sprint = await self.repository.get_sprint(sprint_id)
        if sprint is None:
            raise ErrNotFound()
        project_id = sprint.project_id
        await self.ensure_project_access(user_id, project_id, action=action)
        if action != "read":
            current = await self.repository.get_sprint_for_update(sprint_id)
            if current is None or current.project_id != project_id:
                raise ErrNotFound()

    async def ensure_requirement_access(
        self, user_id: str, requirement_id: str, *, action: ProjectAction = "read"
    ) -> Requirement:
        requirement = await self.repository.get_requirement(requirement_id)
        if requirement is None:
            raise ErrNotFound()
        sprint_id = requirement.sprint_id
        await self.ensure_sprint_access(user_id, sprint_id, action=action)
        if action != "read":
            current = await self.repository.get_requirement_for_update(requirement_id)
            if current is None or current.sprint_id != sprint_id:
                raise ErrNotFound()
            return current
        return requirement

    async def ensure_collection_access(
        self, user_id: str, collection_id: str, *, action: ProjectAction = "read"
    ) -> None:
        collection = await self.repository.get_collection(collection_id)
        if collection is None:
            raise ErrNotFound()
        await self.ensure_project_access(user_id, collection.project_id, action=action)

    async def validate_task_scope(
        self, task: TaskScope, resources: ScopeResources | None = None
    ) -> None:
        """Reject legacy or new references outside the task's project and sprint."""
        if resources is None:
            resources = await self.repository.task_scope_resources([task])
        requirements, sprints, orders = resources
        sprint_id = task.sprint_id
        if sprint_id:
            sprint = sprints.get(sprint_id)
            if sprint is None or sprint.project_id != task.project_id:
                raise ErrNotFound()
        if task.requirement_id:
            requirement = requirements.get(task.requirement_id)
            if requirement is None:
                raise ErrNotFound()
            sprint = sprints.get(requirement.sprint_id)
            if sprint is None or sprint.project_id != task.project_id:
                raise ErrNotFound()
            if sprint_id and requirement.sprint_id != sprint_id:
                raise ErrBadRequest()
        order_id = getattr(task, "order_id", "")
        if order_id:
            order = orders.get(order_id)
            if order is None or order.project_id != task.project_id or order.sprint_id != sprint_id:
                raise ErrNotFound()

    async def owned_task(
        self,
        user_id: str,
        task_id: str,
        kind: str | None = None,
        *,
        action: ProjectAction = "read",
        current_read: bool = False,
    ) -> AiGenerateTask:
        getter = self.repository.get_task_for_update if current_read else self.repository.get_task
        task = await getter(task_id)
        if task is None:
            raise ErrNotFound()
        if kind and task.task_type != task_type_for(kind):
            raise ErrNotFound()
        await self.ensure_project_access(user_id, task.project_id, action=action)
        await self.validate_task_scope(task)
        return task
