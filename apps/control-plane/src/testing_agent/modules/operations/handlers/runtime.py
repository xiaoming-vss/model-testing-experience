from typing import Any

from fastapi import Depends

from testing_agent.api.deps_runtime import runtime_service
from testing_agent.core.errors import success_payload
from testing_agent.schemas.runtime import NodeUpdate, Policy
from testing_agent.services.runtime import RuntimeService


async def overview(service: RuntimeService = Depends(runtime_service)) -> dict[str, Any]:
    return success_payload(await service.overview())


async def update_node(
    body: NodeUpdate, service: RuntimeService = Depends(runtime_service)
) -> dict[str, Any]:
    await service.update_node(body)
    return success_payload({})


async def update_policy(
    body: Policy, service: RuntimeService = Depends(runtime_service)
) -> dict[str, Any]:
    await service.update_policy(body)
    return success_payload({})


async def database(service: RuntimeService = Depends(runtime_service)) -> dict[str, Any]:
    return success_payload(await service.database())
