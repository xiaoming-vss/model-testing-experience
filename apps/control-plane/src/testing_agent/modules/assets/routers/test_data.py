from fastapi import APIRouter

from testing_agent.modules.assets.handlers.test_data import asset_detail, list_assets, publish_asset
from testing_agent.schemas.common import ApiResponse
from testing_agent.schemas.test_data import TestDataDetail, TestDataPage, TestDataPublished

router = APIRouter(prefix="/projects/{project_id}/test-data", tags=["Test data"])
router.get("", response_model=ApiResponse[TestDataPage])(list_assets)
router.get("/{asset_id}", response_model=ApiResponse[TestDataDetail])(asset_detail)
router.post("", response_model=ApiResponse[TestDataPublished])(publish_asset)
