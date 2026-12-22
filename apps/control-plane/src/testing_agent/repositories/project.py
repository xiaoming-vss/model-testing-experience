from __future__ import annotations

from sqlalchemy import and_, or_, select

from testing_agent.core.enums import AccountStatus
from testing_agent.models.project import Project
from testing_agent.models.project_member import ProjectMember
from testing_agent.models.user import User
from testing_agent.repositories.base import ResourceRepository


class ProjectRepository(ResourceRepository):
    model = Project
    id_column = "project_id"

    async def get_active_by_user_and_name(self, user_id: str, name: str) -> Project | None:
        return await self.session.scalar(
            select(Project).where(
                Project.user_id == user_id,
                Project.name == name,
            )
        )

    async def list_with_membership(
        self, user_id: str, *, super_admin: bool
    ) -> list[tuple[Project, str | None]]:
        query = select(Project, ProjectMember.role).outerjoin(
            ProjectMember,
            and_(ProjectMember.project_id == Project.project_id, ProjectMember.user_id == user_id),
        )
        if not super_admin:
            query = query.where(or_(Project.user_id == user_id, ProjectMember.id.is_not(None)))
        rows = await self.session.execute(
            query.order_by(Project.created_at.desc(), Project.id.desc())
        )
        return [(project, role) for project, role in rows]

    async def owner(self, user_id: str) -> User | None:
        return await self.session.scalar(select(User).where(User.user_id == user_id))

    async def member_rows(self, project_id: str) -> list[tuple[User, str]]:
        rows = await self.session.execute(
            select(User, ProjectMember.role)
            .join(ProjectMember, ProjectMember.user_id == User.user_id)
            .where(ProjectMember.project_id == project_id)
            .order_by(User.nickname)
        )
        return [(user, role) for user, role in rows]

    async def member_candidates(self, project: Project, search: str, limit: int) -> list[User]:
        membership = select(ProjectMember.id).where(
            ProjectMember.project_id == project.project_id, ProjectMember.user_id == User.user_id
        )
        query = select(User).where(
            User.status == AccountStatus.ACTIVE,
            User.user_id != project.user_id,
            ~membership.exists(),
        )
        if search:
            query = query.where(
                or_(
                    User.nickname.icontains(search, autoescape=True, escape="\\"),
                    User.email.icontains(search, autoescape=True, escape="\\"),
                )
            )
        return list(await self.session.scalars(query.order_by(User.nickname, User.id).limit(limit)))

    async def lock_users(self, ids: list[str]) -> dict[str, User]:
        users = await self.session.scalars(
            select(User)
            .where(User.user_id.in_(ids))
            .order_by(User.user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return {user.user_id: user for user in users}

    async def has_locked_member(self, project_id: str, ids: list[str]) -> bool:
        existing = await self.session.scalar(
            select(ProjectMember.id)
            .where(ProjectMember.project_id == project_id, ProjectMember.user_id.in_(ids))
            .with_for_update()
        )
        return existing is not None
