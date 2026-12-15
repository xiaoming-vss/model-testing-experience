"""Revalidate the exact interface branch and document under the caller's parent locks."""

# transaction-bound: source row verification and snapshot creation share the parent locks.
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.domain.api_interface_config import CONFIG_REF
from testing_agent.domain.generation_chain import API_INTERFACE_CONFIG
from testing_agent.domain.generation_source_closure import RootSnapshot, SourceClosureError
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.repositories.generation_candidate_storage import candidate_stage_scope
from testing_agent.schemas.generation_candidates import CandidateRunRequest
from testing_agent.services.api_interface_config_source import (
    configured_source_roots,
    current_interface_configuration,
    lock_configured_definitions,
    lock_frozen_configured_root,
)
from testing_agent.services.api_interface_match_source import (
    selected_stage_source,
)


async def perf_roots(
    session: AsyncSession,
    task: AiGenerateTask,
    source: dict[str, Any],
    document: RootSnapshot,
    *,
    freeze: bool = False,
) -> tuple[RootSnapshot, ...]:
    scope = await candidate_stage_scope(
        session, requirement_id=task.requirement_id, kind="api", stage=API_INTERFACE_CONFIG
    )
    if scope is None or scope[2].project_id != task.project_id:
        raise SourceClosureError("pending_upstream")
    api_task = scope[2]
    current = await current_interface_configuration(session, task=api_task)
    if not current or not current["interfaceIds"]:
        raise SourceClosureError("pending_upstream")
    api: dict[str, Any] | None
    if freeze:
        root, repositories, interfaces = await lock_configured_definitions(
            session, task=api_task, interface_ids=current["interfaceIds"]
        )
        api = source["perfApiSource"] = {
            "taskId": api_task.task_id,
            "requirementId": task.requirement_id,
            CONFIG_REF: current,
            "softwareRepositories": repositories,
            "interfaces": interfaces,
        }
    else:
        api = source.get("perfApiSource")
        if not isinstance(api, dict) or api.get(CONFIG_REF) != current:
            raise SourceClosureError("source_stale")
        root = await lock_frozen_configured_root(session, task=api_task, source=api)
    return (document, *configured_source_roots(api_task, api, root))


async def prepare_perf_sources(
    session: AsyncSession,
    task: AiGenerateTask,
    source: dict[str, Any],
    document: RootSnapshot,
    stage: str,
    request: CandidateRunRequest,
) -> tuple[RootSnapshot, ...]:
    if stage != "perf_scenarios":
        parent = {"perf_plans": "perf_scenarios", "perf_cases": "perf_plans"}[stage]
        upstream = await selected_stage_source(
            session, task=task, stage=parent, request=request, kind="perf"
        )
        if not upstream:
            raise SourceClosureError("pending_upstream")
        source["perfApiSource"] = upstream.get("perfApiSource")
    return await perf_roots(session, task, source, document, freeze=stage == "perf_scenarios")
