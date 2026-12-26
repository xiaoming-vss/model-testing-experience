"""Requirement generation panorama and UI source options."""

from fastapi import Depends

from testing_agent.api.deps import get_current_user_id, get_generation_chain
from testing_agent.core.errors import success_payload
from testing_agent.schemas.generation_chain import (
    UiGenerationSourceOptions,
)
from testing_agent.schemas.requirement_design import DesignKind
from testing_agent.services.generation_chain import GenerationChainService
from testing_agent.services.repository_profile_current import RepositoryProfileCurrent


async def get_generation_chains(
    requirement_id: str,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
):
    return success_payload(await service.overview(requirement_id, user_id))


async def get_generation_chain_view(
    requirement_id: str,
    kind: DesignKind,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
):
    return success_payload(await service.chain_view(requirement_id, kind, user_id))


async def get_ui_generation_source_options(
    requirement_id: str,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
):
    options = await RepositoryProfileCurrent(service).ui_source_options(requirement_id, user_id)
    return success_payload(UiGenerationSourceOptions.model_validate(options))
