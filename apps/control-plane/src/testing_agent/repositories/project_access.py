"""Database reads for project access and transaction-scoped authorization."""

from sqlalchemy import select

from testing_agent.models.project import Project
from testing_agent.models.project_member import ProjectMember
from testing_agent.models.user import User
from testing_agent.repositories.base import BaseRepository


class ProjectAccessRepository(BaseRepository):
    async def is_super_admin(self, user_id: str, *, for_share: bool = False) -> bool:
        query = select(User.is_super_admin).where(User.user_id == user_id)
        if for_share:
            query = query.with_for_update(read=True)
        return bool(await self.session.scalar(query))

    async def member_role(
        self, user_id: str, project_id: str, *, for_share: bool = False
    ) -> str | None:
        query = select(ProjectMember.role).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == user_id
        )
        if for_share:
            query = query.with_for_update(read=True)
        return await self.session.scalar(query)

    async def project(
        self, project_id: str, *, lock: bool = False, for_share: bool = False
    ) -> Project | None:
        statement = select(Project).where(Project.project_id == project_id)
        if lock or for_share:
            statement = statement.with_for_update(read=for_share).execution_options(
                populate_existing=True
            )
        return await self.session.scalar(statement)
