from __future__ import annotations

from fastapi import APIRouter

from testing_agent.modules.connections.handlers.resource_binding import (
    bind_project,
    list_project_bindings,
    unbind_project,
    update_project_binding,
)
from testing_agent.schemas.common import ApiResponse, EmptyData, ListResponse
from testing_agent.schemas.resource_binding import ResourceBindingResponse

router = APIRouter()

router.post(
    "/projects/{project_id}/bindings",
    response_model=ApiResponse[ResourceBindingResponse],
)(bind_project)
router.get(
    "/projects/{project_id}/bindings",
    response_model=ApiResponse[ListResponse[ResourceBindingResponse]],
)(list_project_bindings)
router.patch(
    "/projects/{project_id}/bindings/{binding_id}",
    response_model=ApiResponse[ResourceBindingResponse],
)(update_project_binding)
router.delete(
    "/projects/{project_id}/bindings/{binding_id}",
    response_model=ApiResponse[EmptyData],
)(unbind_project)
