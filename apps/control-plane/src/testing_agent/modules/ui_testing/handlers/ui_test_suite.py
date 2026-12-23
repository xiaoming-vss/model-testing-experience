from __future__ import annotations

from fastapi import Depends

from testing_agent.api.deps import (
    get_current_user_id,
    get_ui_test_suite_service,
)
from testing_agent.core.errors import success_payload
from testing_agent.schemas.ui_test_case import UiItemOrder, UiItemPatch, UiItemsRequest
from testing_agent.schemas.ui_test_suite import (
    UiSuiteRequest,
    UiSuiteUpdateRequest,
)
from testing_agent.services.ui_test_suite import UiTestSuiteService


async def create_project_ui_suite(
    project_id: str,
    body: UiSuiteRequest,
    user_id: str = Depends(get_current_user_id),
    service: UiTestSuiteService = Depends(get_ui_test_suite_service),
):
    return success_payload(await service.create_in_project(user_id, project_id, body))


async def list_project_ui_suites(
    project_id: str,
    user_id: str = Depends(get_current_user_id),
    service: UiTestSuiteService = Depends(get_ui_test_suite_service),
):
    return success_payload(await service.list_by_project(user_id, project_id))


async def get_ui_suite(
    suite_id: str,
    user_id: str = Depends(get_current_user_id),
    service: UiTestSuiteService = Depends(get_ui_test_suite_service),
):
    return success_payload(await service.get(user_id, suite_id))


async def update_ui_suite(
    suite_id: str,
    body: UiSuiteUpdateRequest,
    user_id: str = Depends(get_current_user_id),
    service: UiTestSuiteService = Depends(get_ui_test_suite_service),
):
    return success_payload(
        await service.update(user_id, suite_id, body.model_dump(by_alias=True, exclude_unset=True))
    )


async def delete_ui_suite(
    suite_id: str,
    user_id: str = Depends(get_current_user_id),
    service: UiTestSuiteService = Depends(get_ui_test_suite_service),
):
    return success_payload(await service.delete(user_id, suite_id))


async def list_suite_items(
    suite_id: str,
    user_id: str = Depends(get_current_user_id),
    service: UiTestSuiteService = Depends(get_ui_test_suite_service),
) -> dict:
    return success_payload(await service.items(user_id, suite_id))


async def add_suite_items(
    suite_id: str,
    body: UiItemsRequest,
    user_id: str = Depends(get_current_user_id),
    service: UiTestSuiteService = Depends(get_ui_test_suite_service),
) -> dict:
    return success_payload(await service.add_items(user_id, suite_id, body.case_ids))


async def order_suite_items(
    suite_id: str,
    body: UiItemOrder,
    user_id: str = Depends(get_current_user_id),
    service: UiTestSuiteService = Depends(get_ui_test_suite_service),
) -> dict:
    return success_payload(await service.edit_items(user_id, suite_id, item_ids=body.item_ids))


async def patch_suite_item(
    suite_id: str,
    item_id: str,
    body: UiItemPatch,
    user_id: str = Depends(get_current_user_id),
    service: UiTestSuiteService = Depends(get_ui_test_suite_service),
) -> dict:
    return success_payload(
        await service.edit_items(user_id, suite_id, item_id=item_id, enabled=body.enabled)
    )


async def remove_suite_item(
    suite_id: str,
    item_id: str,
    user_id: str = Depends(get_current_user_id),
    service: UiTestSuiteService = Depends(get_ui_test_suite_service),
) -> dict:
    return success_payload(await service.edit_items(user_id, suite_id, item_id=item_id))
