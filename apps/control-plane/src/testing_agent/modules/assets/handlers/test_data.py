from fastapi import Depends, Query

from testing_agent.api.deps import get_current_user_id, get_file_service
from testing_agent.core.errors import success_payload
from testing_agent.schemas.test_data import TestDataPublication
from testing_agent.services.stored_file import StoredFileService
from testing_agent.services.test_data import TestDataService


async def list_assets(
    project_id: str,
    search: str = Query("", max_length=255),
    page: int = Query(1, ge=1),
    page_size: int = Query(30, alias="pageSize", ge=1, le=100),
    user_id: str = Depends(get_current_user_id),
    files: StoredFileService = Depends(get_file_service),
):
    return success_payload(
        await TestDataService(files).list(user_id, project_id, search, page, page_size)
    )


async def asset_detail(
    project_id: str,
    asset_id: str,
    user_id: str = Depends(get_current_user_id),
    files: StoredFileService = Depends(get_file_service),
):
    return success_payload(await TestDataService(files).detail(user_id, project_id, asset_id))


async def publish_asset(
    project_id: str,
    body: TestDataPublication,
    user_id: str = Depends(get_current_user_id),
    files: StoredFileService = Depends(get_file_service),
):
    return success_payload(await TestDataService(files).publish(user_id, project_id, body))
