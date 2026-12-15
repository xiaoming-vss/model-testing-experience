from fastapi import APIRouter, Depends

from testing_agent.api.deps_auth import require_super_admin
from testing_agent.modules.operations.handlers.runtime import (
    database,
    overview,
    update_node,
    update_policy,
)
from testing_agent.schemas.common import ApiResponse, EmptyData
from testing_agent.schemas.runtime import DatabaseView, RuntimeView

router = APIRouter(prefix="/admin/runtime", dependencies=[Depends(require_super_admin)])
router.get("", response_model=ApiResponse[RuntimeView])(overview)
router.put("/nodes", response_model=ApiResponse[EmptyData])(update_node)
router.put("/policies", response_model=ApiResponse[EmptyData])(update_policy)
router.get("/database", response_model=ApiResponse[DatabaseView])(database)
