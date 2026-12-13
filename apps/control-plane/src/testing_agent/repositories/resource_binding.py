from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select

from testing_agent.models.project import Project
from testing_agent.models.resource_binding import ResourceBinding
from testing_agent.repositories.base import ResourceRepository


class ResourceBindingRepository(ResourceRepository):
    model = ResourceBinding
    id_column = "binding_id"

    async def get_project(self, project_id: str) -> Project | None:
        return await self.session.scalar(select(Project).where(Project.project_id == project_id))

    async def get_project_for_update(self, project_id: str) -> Project | None:
        return await self.session.scalar(
            select(Project)
            .where(Project.project_id == project_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def active_project_binding(self, project_id: str) -> ResourceBinding | None:
        return await self.session.scalar(
            select(ResourceBinding)
            .where(
                ResourceBinding.local_resource_type == "project",
                ResourceBinding.local_resource_id == project_id,
                ResourceBinding.provider == "zentao",
                ResourceBinding.status == "active",
            )
            .order_by(ResourceBinding.id.asc())
            .limit(1)
        )

    async def exists_active_by_remote_resource(
        self,
        provider: str,
        connection_id: str,
        remote_resource_type: str,
        remote_resource_id: str,
        *,
        instance: str | None = None,
    ) -> bool:
        row = await self.session.scalar(
            select(ResourceBinding.binding_id)
            .where(
                ResourceBinding.provider == provider,
                (
                    ResourceBinding.instance_key == instance
                    if instance is not None
                    else ResourceBinding.connection_id == connection_id
                ),
                ResourceBinding.remote_resource_type == remote_resource_type,
                ResourceBinding.remote_resource_id == remote_resource_id,
                ResourceBinding.status == "active",
            )
            .limit(1)
        )
        return row is not None

    async def list_project_bindings(self, project_id: str) -> Sequence[ResourceBinding]:
        """项目绑定列表:仅返回禅道绑定;GitLab 群组绑定已移除。"""
        return list(
            (
                await self.session.scalars(
                    select(ResourceBinding)
                    .where(
                        ResourceBinding.local_resource_type == "project",
                        ResourceBinding.local_resource_id == project_id,
                        ResourceBinding.provider == "zentao",
                    )
                    .order_by(ResourceBinding.created_at.desc())
                )
            ).all()
        )

    async def get(
        self, resource_type: str, resource_id: str, binding_id: str
    ) -> ResourceBinding | None:
        return await self.session.scalar(
            select(ResourceBinding).where(
                ResourceBinding.binding_id == binding_id,
                ResourceBinding.local_resource_type == resource_type,
                ResourceBinding.local_resource_id == resource_id,
            )
        )
