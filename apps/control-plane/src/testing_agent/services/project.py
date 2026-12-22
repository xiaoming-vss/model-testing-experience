from __future__ import annotations

import builtins
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from testing_agent.core.enums import AccountStatus
from testing_agent.core.errors import (
    AppError,
    ErrAccountDisabled,
    ErrBadRequest,
    ErrNotFound,
    ErrProjectNameAlreadyUse,
)
from testing_agent.core.sid import new_id
from testing_agent.domain.project_policy import effective_project_role
from testing_agent.models.project import Project
from testing_agent.models.project_member import ProjectMember
from testing_agent.models.user import User
from testing_agent.repositories.project import ProjectRepository
from testing_agent.schemas.project import (
    CreateProjectRequest,
    ProjectResponse,
    UpdateProjectRequest,
)
from testing_agent.schemas.project_member import (
    AddProjectMemberRequest,
    AddProjectMembersBatchRequest,
)
from testing_agent.services.common import list_payload
from testing_agent.services.name_conflict import rollback_on_name_conflict
from testing_agent.services.project_access import (
    ProjectAction,
    allowed_actions,
    is_super_admin,
    require_project_access,
)
from testing_agent.services.resource_deletion import ResourceDeletion, SqlResourceDeletion
from testing_agent.services.worker_authorization import notify_revoked_executions, revoke_executions


def dump_project(project: Project, role: str = "owner", super_admin: bool = False) -> dict:
    data = ProjectResponse.model_validate(project)
    data.role = role
    data.permissions = allowed_actions(role)
    data.is_super_admin = super_admin
    return data.model_dump(by_alias=True, mode="json")


class ProjectService:
    def __init__(
        self, projects: ProjectRepository, *, deletion: ResourceDeletion | None = None
    ) -> None:
        self.deletion = deletion or SqlResourceDeletion()
        self.projects = projects

    async def get_accessible_entity(
        self, user_id: str, project_id: str, *, action: ProjectAction = "read"
    ) -> Project:
        project = await self.projects.get_active_by_id(project_id)
        if project is None:
            raise ErrNotFound()
        await require_project_access(self.projects.session, user_id, project, action)
        return project

    async def create(self, user_id: str, body: CreateProjectRequest) -> dict:
        user = await self.projects.session.scalar(
            select(User).where(User.user_id == user_id).with_for_update()
        )
        if user is None:
            raise ErrNotFound()
        exists = await self.projects.get_active_by_user_and_name(user_id, body.name)
        if exists is not None:
            raise ErrProjectNameAlreadyUse()
        project = Project(
            project_id=new_id(),
            user_id=user_id,
            name=body.name,
            description=body.description,
        )
        self.projects.add(project)
        async with rollback_on_name_conflict(self.projects):
            await self.projects.commit()
        await self.projects.refresh(project)
        return dump_project(project, super_admin=bool(user.is_super_admin))

    async def list(self, user_id: str) -> dict[str, Any]:
        super_admin = await is_super_admin(self.projects.session, user_id)
        rows = await self.projects.list_with_membership(user_id, super_admin=super_admin)
        return list_payload(
            [
                dump_project(
                    row,
                    effective_project_role(
                        is_owner=row.user_id == user_id,
                        member_role=role,
                        is_super_admin=super_admin,
                    ),
                    super_admin,
                )
                for row, role in rows
            ]
        )

    async def get(self, user_id: str, project_id: str) -> dict:
        project = await self.projects.get_active_by_id(project_id)
        if project is None:
            raise ErrNotFound()
        role = await require_project_access(self.projects.session, user_id, project, "project_read")
        return dump_project(project, role, await is_super_admin(self.projects.session, user_id))

    async def update(self, user_id: str, project_id: str, body: UpdateProjectRequest) -> dict:
        project = await self.get_accessible_entity(user_id, project_id, action="manage")
        fields = body.model_fields_set
        if "name" in fields:
            if body.name is None:
                raise ErrBadRequest()
            if body.name != project.name:
                exists = await self.projects.get_active_by_user_and_name(project.user_id, body.name)
                if exists is not None:
                    raise ErrProjectNameAlreadyUse()
                project.name = body.name
        if "description" in fields:
            if body.description is None:
                raise ErrBadRequest()
            project.description = body.description
        async with rollback_on_name_conflict(self.projects):
            await self.projects.commit()
        await self.projects.refresh(project)
        return dump_project(project, "owner", await is_super_admin(self.projects.session, user_id))

    async def delete(self, user_id: str, project_id: str) -> dict:
        project = await self.get_accessible_entity(user_id, project_id, action="manage")
        revoked = await revoke_executions(self.projects.session, project_id=project_id)
        await self.deletion.delete(self.projects.session, project)
        await self.projects.commit()
        await notify_revoked_executions(revoked)
        return {}

    async def add_member(
        self, user_id: str, project_id: str, body: AddProjectMemberRequest
    ) -> dict:
        session = self.projects.session
        target = await session.scalar(
            select(User).where(User.nickname == body.name).with_for_update()
        )
        project = await self._locked_project(user_id, project_id)
        if target is None:
            raise ErrNotFound()
        return (await self._insert_members(project, [target], body.role))[0]

    async def member_candidates(
        self, user_id: str, project_id: str, search: str, limit: int
    ) -> dict:
        project = await self.get_accessible_entity(user_id, project_id, action="manage")
        users = await self.projects.member_candidates(project, search.strip(), limit)
        return list_payload([self._identity(user) for user in users])

    @staticmethod
    def _identity(user: User) -> dict:
        return {"userId": user.user_id, "name": user.nickname, "email": user.email}

    async def add_members(
        self, user_id: str, project_id: str, body: AddProjectMembersBatchRequest
    ) -> dict:
        users = await self.projects.lock_users(body.user_ids)
        project = await self._locked_project(user_id, project_id)
        if any(uid not in users for uid in body.user_ids):
            raise ErrNotFound()
        targets = [users[uid] for uid in body.user_ids]
        return list_payload(await self._insert_members(project, targets, body.role))

    async def _insert_members(
        self, project: Project, targets: builtins.list[User], role: str
    ) -> builtins.list[dict]:
        if any((user.status or AccountStatus.ACTIVE) != AccountStatus.ACTIVE for user in targets):
            raise ErrAccountDisabled()
        ids = [user.user_id for user in targets]
        if project.user_id in ids or await self.projects.has_locked_member(project.project_id, ids):
            raise AppError(2006, "用户已是项目成员", 409)
        session = self.projects.session
        items = [{**self._identity(user), "role": role} for user in targets]
        session.add_all(
            ProjectMember(project_id=project.project_id, user_id=uid, role=role) for uid in ids
        )
        try:
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            raise AppError(2006, "用户已是项目成员", 409) from exc
        return items

    async def list_members(self, user_id: str, project_id: str) -> dict:
        project = await self.projects.get_active_by_id(project_id)
        if project is None:
            raise ErrNotFound()
        await require_project_access(self.projects.session, user_id, project)
        owner = await self.projects.owner(project.user_id)
        items = []
        if owner is not None:
            items.append({**self._identity(owner), "role": "owner"})
        items.extend(
            {**self._identity(user), "role": role}
            for user, role in await self.projects.member_rows(project_id)
        )
        return list_payload(items)

    async def _locked_project(
        self, user_id: str, project_id: str, *, manage: bool = True
    ) -> Project:
        session = self.projects.session
        project = await session.scalar(
            select(Project)
            .where(Project.project_id == project_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if project is None:
            raise ErrNotFound()
        await require_project_access(
            session, user_id, project, "manage" if manage else "project_read"
        )
        return project

    async def change_member(self, user_id: str, project_id: str, target_id: str, role: str) -> dict:
        project = await self._locked_project(user_id, project_id)
        if target_id == project.user_id:
            raise AppError(2007, "所有者必须通过所有权转移变更", 409)
        member = await self.projects.session.scalar(
            select(ProjectMember).where(
                ProjectMember.project_id == project_id, ProjectMember.user_id == target_id
            )
        )
        if member is None:
            raise ErrNotFound()
        revoked = []
        if "read" in allowed_actions(member.role) and "read" not in allowed_actions(role):
            revoked = await revoke_executions(
                self.projects.session, actor=target_id, project_id=project_id
            )
        elif "write" in allowed_actions(member.role) and "write" not in allowed_actions(role):
            from testing_agent.services.integration_lifecycle import revoke_integrations

            await revoke_integrations(self.projects.session, actor=target_id, project_id=project_id)
        member.role = role
        await self.projects.commit()
        await notify_revoked_executions(revoked)
        return {}

    async def remove_member(self, user_id: str, project_id: str, target_id: str) -> dict:
        project = await self._locked_project(user_id, project_id, manage=user_id != target_id)
        if target_id == project.user_id:
            raise AppError(2007, "所有者退出前必须转移或删除项目", 409)
        member = await self.projects.session.scalar(
            select(ProjectMember).where(
                ProjectMember.project_id == project_id, ProjectMember.user_id == target_id
            )
        )
        if member is None:
            raise ErrNotFound()
        revoked = await revoke_executions(
            self.projects.session, actor=target_id, project_id=project_id
        )
        await self.projects.session.delete(member)
        await self.projects.commit()
        await notify_revoked_executions(revoked)
        return {}

    async def transfer(self, user_id: str, project_id: str, target_id: str) -> dict:
        session = self.projects.session
        users = await self.projects.lock_users([user_id, target_id])
        target = users.get(target_id)
        project = await self._locked_project(user_id, project_id)
        member = await session.scalar(
            select(ProjectMember).where(
                ProjectMember.project_id == project_id, ProjectMember.user_id == target_id
            )
        )
        if target is None or member is None:
            raise ErrNotFound()
        if (target.status or "active") != "active":
            raise ErrAccountDisabled()
        # The legacy owner/name uniqueness also applies to transferred projects.
        if await self.projects.get_active_by_user_and_name(target_id, project.name) is not None:
            raise ErrProjectNameAlreadyUse()
        await session.delete(member)
        await session.flush()
        session.add(ProjectMember(project_id=project_id, user_id=project.user_id, role="member"))
        project.user_id = target_id
        async with rollback_on_name_conflict(self.projects):
            await session.commit()
        admin = await is_super_admin(session, user_id)
        return dump_project(project, "owner" if admin else "member", admin)
