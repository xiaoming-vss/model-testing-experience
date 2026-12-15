"""HTTP adapters for the requirement API interface configuration stage."""

from fastapi import Depends, Query

from testing_agent.api.deps import get_current_user_id, get_generation_chain
from testing_agent.core.errors import success_payload
from testing_agent.schemas.api_dependency_graph import (
    ScenarioCollectionImport,
    ScenarioCollectionSource,
)
from testing_agent.schemas.api_interface_config import (
    ConfigCreate,
    ConfigEdit,
    ConfigPatch,
    ConfigRun,
)
from testing_agent.services.api_interface_config import ApiInterfaceConfig
from testing_agent.services.api_interface_config_match import InterfaceConfigMatch
from testing_agent.services.api_scenario_collection import (
    import_scenario_collection,
    preview_scenario_collection,
)
from testing_agent.services.generation_chain import GenerationChainService


def configuration(
    requirement_id: str,
    actor_id: str = Depends(get_current_user_id),
    chain: GenerationChainService = Depends(get_generation_chain),
) -> ApiInterfaceConfig:
    return ApiInterfaceConfig(chain, requirement_id, actor_id)


async def current(config: ApiInterfaceConfig = Depends(configuration)):
    return success_payload(await config.current())


async def legacy_sources(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, alias="pageSize", ge=1, le=100),
    config: ApiInterfaceConfig = Depends(configuration),
):
    return success_payload(await config.legacy_seed_list(page, page_size))


async def continuation(
    candidate_id: str | None = Query(None, alias="candidateId", min_length=1, max_length=64),
    content_token: str | None = Query(None, alias="contentToken", min_length=1, max_length=64),
    config: ApiInterfaceConfig = Depends(configuration),
):
    return success_payload(await config.continuation(candidate_id, content_token))


async def candidates(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, alias="pageSize", ge=1, le=100),
    config: ApiInterfaceConfig = Depends(configuration),
):
    return success_payload(await config.list(page, page_size))


async def detail(candidate_id: str, config: ApiInterfaceConfig = Depends(configuration)):
    return success_payload(await config.detail(candidate_id))


async def create(body: ConfigCreate, config: ApiInterfaceConfig = Depends(configuration)):
    return success_payload(await config.mutate(body))


async def patch(
    candidate_id: str, body: ConfigPatch, config: ApiInterfaceConfig = Depends(configuration)
):
    return success_payload(await config.mutate(body, candidate_id=candidate_id))


async def derive(
    candidate_id: str, body: ConfigEdit, config: ApiInterfaceConfig = Depends(configuration)
):
    result = await config.mutate(body, candidate_id=candidate_id, derive=True)
    result.pop("replayed", None)
    return success_payload(result)


async def run(body: ConfigRun, config: ApiInterfaceConfig = Depends(configuration)):
    return success_payload(await InterfaceConfigMatch(config).start(body))


async def latest_attempt(config: ApiInterfaceConfig = Depends(configuration)):
    return success_payload(await InterfaceConfigMatch(config).attempt(None))


async def attempt(attempt_id: str, config: ApiInterfaceConfig = Depends(configuration)):
    return success_payload(await InterfaceConfigMatch(config).attempt(attempt_id))


async def scenario_preview(
    body: ScenarioCollectionSource, config: ApiInterfaceConfig = Depends(configuration)
):
    return success_payload(await preview_scenario_collection(config, body))


async def scenario_import(
    body: ScenarioCollectionImport, config: ApiInterfaceConfig = Depends(configuration)
):
    return success_payload(await import_scenario_collection(config, body))
