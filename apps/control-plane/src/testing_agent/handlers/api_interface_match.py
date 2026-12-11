"""HTTP adapters for requirement-scoped interface matching."""

from typing import Any

from fastapi import Depends

from testing_agent.api.deps import get_current_user_id, get_generation_chain
from testing_agent.core.errors import success_payload
from testing_agent.schemas.api_interface_match import (
    RetryExtraction,
)
from testing_agent.services.api_interface_match import ApiInterfaceMatch
from testing_agent.services.generation_chain import GenerationChainService


def workflow(
    requirement_id: str,
    actor_id: str = Depends(get_current_user_id),
    chain: GenerationChainService = Depends(get_generation_chain),
) -> ApiInterfaceMatch:
    return ApiInterfaceMatch(chain, requirement_id, actor_id)


async def latest_match(app: ApiInterfaceMatch = Depends(workflow)) -> dict[str, Any]:
    return success_payload({"run": await app.read(None)})


async def read_match(run_id: str, app: ApiInterfaceMatch = Depends(workflow)) -> dict[str, Any]:
    return success_payload({"run": await app.read(run_id)})


async def retry_match_extraction(
    confirmation_id: str, body: RetryExtraction, app: ApiInterfaceMatch = Depends(workflow)
) -> dict[str, Any]:
    return success_payload(await app.retry_extraction(confirmation_id, body))
