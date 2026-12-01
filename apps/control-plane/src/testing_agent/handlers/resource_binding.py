from __future__ import annotations

from fastapi import Depends

from testing_agent.api.deps import get_current_user_id, get_resource_binding_service
from testing_agent.core.errors import success_payload
from testing_agent.schemas.resource_binding import (
    ResourceBindingRequest,
    UpdateResourceBindingRequest,
)
from testing_agent.services.resource_binding import ResourceBindingService


async def bind_project(
    project_id: str,
    body: ResourceBindingRequest,
    user_id: str = Depends(get_current_user_id),
    service: ResourceBindingService = Depends(get_resource_binding_service),
):
    return success_payload(
        await service.create("project", project_id, body.model_dump(by_alias=True), user_id)
    )


async def list_project_bindings(
    project_id: str,
    user_id: str = Depends(get_current_user_id),
    service: ResourceBindingService = Depends(get_resource_binding_service),
):
    return success_payload(await service.list("project", project_id, user_id))


async def update_project_binding(
    project_id: str,
    binding_id: str,
    body: UpdateResourceBindingRequest,
    user_id: str = Depends(get_current_user_id),
    service: ResourceBindingService = Depends(get_resource_binding_service),
):
    return success_payload(
        await service.update(
            "project", project_id, binding_id, body.model_dump(by_alias=True), user_id
        )
    )


async def unbind_project(
    project_id: str,
    binding_id: str,
    user_id: str = Depends(get_current_user_id),
    service: ResourceBindingService = Depends(get_resource_binding_service),
):
    return success_payload(await service.delete("project", project_id, binding_id, user_id))
