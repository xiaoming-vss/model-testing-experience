from __future__ import annotations

from typing import Literal

from fastapi import Depends, Query, Request

from testing_agent.api.deps import get_current_user_id, get_ui_test_case_service
from testing_agent.core.errors import success_payload
from testing_agent.schemas.case_lifecycle import CaseInvalidationRequest
from testing_agent.schemas.ui_test_case import (
    UiCaseRequest,
    UiCaseUpdateRequest,
    UiLinkCreate,
    UiLinkPatch,
)
from testing_agent.services.ui_test_case import UiTestCaseService


async def create_ui_case(
    project_id: str,
    body: UiCaseRequest,
    user_id: str = Depends(get_current_user_id),
    service: UiTestCaseService = Depends(get_ui_test_case_service),
):
    return success_payload(await service.create(user_id, project_id, body))


async def list_ui_cases(
    project_id: str,
    invalidated: bool | None = Query(default=None),
    software_repository_id: str | None = Query(None, alias="softwareRepositoryId"),
    requirement_id: str | None = Query(None, alias="requirementId"),
    module: str | None = None,
    binding_status: Literal["all", "bound", "unbound", "needs_review"] = Query(
        "all", alias="bindingStatus"
    ),
    keyword: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100, alias="pageSize"),
    user_id: str = Depends(get_current_user_id),
    service: UiTestCaseService = Depends(get_ui_test_case_service),
):
    return success_payload(
        await service.list(
            user_id,
            project_id,
            invalidated=invalidated,
            software_repository_id=software_repository_id,
            requirement_id=requirement_id,
            module=module,
            binding_status=binding_status,
            keyword=keyword,
            page=page,
            page_size=page_size,
        )
    )


async def batch_invalidate_ui_cases(
    project_id: str,
    body: CaseInvalidationRequest,
    user_id: str = Depends(get_current_user_id),
    service: UiTestCaseService = Depends(get_ui_test_case_service),
):
    return success_payload(
        await service.batch_set_invalidated(user_id, project_id, body.case_ids, body.invalidated)
    )


async def get_ui_case(
    case_id: str,
    user_id: str = Depends(get_current_user_id),
    service: UiTestCaseService = Depends(get_ui_test_case_service),
):
    return success_payload(await service.get(user_id, case_id))


async def update_ui_case(
    case_id: str,
    body: UiCaseUpdateRequest,
    user_id: str = Depends(get_current_user_id),
    service: UiTestCaseService = Depends(get_ui_test_case_service),
):
    return success_payload(
        await service.update(user_id, case_id, body.model_dump(by_alias=True, exclude_unset=True))
    )


async def delete_ui_case(
    case_id: str,
    user_id: str = Depends(get_current_user_id),
    service: UiTestCaseService = Depends(get_ui_test_case_service),
):
    return success_payload(await service.delete(user_id, case_id))


async def import_ui_cases(
    project_id: str,
    request: Request,
    user_id: str = Depends(get_current_user_id),
    service: UiTestCaseService = Depends(get_ui_test_case_service),
) -> dict:
    if request.headers.get("content-type", "").startswith(
        ("multipart/", "application/x-www-form-urlencoded")
    ):
        async with request.form() as form:
            return success_payload(
                await service.import_cases(
                    user_id, project_id, form.get("payload"), form.get("file")
                )
            )
    return success_payload(
        await service.import_cases(user_id, project_id, await request.body(), None)
    )


async def summary_ui_cases(
    project_id: str,
    user_id: str = Depends(get_current_user_id),
    service: UiTestCaseService = Depends(get_ui_test_case_service),
) -> dict:
    return success_payload(await service.summary(user_id, project_id))


async def bind_function(
    case_id: str,
    body: UiLinkCreate,
    user_id: str = Depends(get_current_user_id),
    service: UiTestCaseService = Depends(get_ui_test_case_service),
) -> dict:
    return success_payload(await service.change_link(user_id, case_id, body=body))


async def edit_function_link(
    case_id: str,
    link_id: str,
    body: UiLinkPatch,
    user_id: str = Depends(get_current_user_id),
    service: UiTestCaseService = Depends(get_ui_test_case_service),
) -> dict:
    return success_payload(await service.change_link(user_id, case_id, link_id, body))


async def review_function_link(
    case_id: str,
    link_id: str,
    user_id: str = Depends(get_current_user_id),
    service: UiTestCaseService = Depends(get_ui_test_case_service),
) -> dict:
    return success_payload(await service.change_link(user_id, case_id, link_id, review=True))


async def unbind_function(
    case_id: str,
    link_id: str,
    user_id: str = Depends(get_current_user_id),
    service: UiTestCaseService = Depends(get_ui_test_case_service),
) -> dict:
    return success_payload(await service.change_link(user_id, case_id, link_id))
