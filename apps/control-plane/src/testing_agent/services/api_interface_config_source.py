"""Resolve the adopted selection and verify frozen interface-library definitions."""

# transaction-bound: source identity and interface rows stay locked through dispatch or adoption.

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.errors import AppError, ErrBadRequest
from testing_agent.domain.api_interface_config import (
    CONFIG_REF,
    CONFIG_VERSION,
    InterfaceConfigSelection,
    configuration_scope,
)
from testing_agent.domain.generation_chain import API_INTERFACE_CONFIG as STAGE
from testing_agent.domain.generation_root_fingerprints import (
    IncompleteRootInput,
    fingerprint_root_input,
)
from testing_agent.domain.generation_source_closure import RootSnapshot, SourceClosureError
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.repositories.api_interface_config import configuration_candidate
from testing_agent.repositories.generation_candidate_storage import (
    candidate_stage_scope,
    lock_stage_content,
)
from testing_agent.repositories.generation_root_inputs import lock_api_generation_source


async def current_interface_configuration(
    session: AsyncSession, *, task: AiGenerateTask
) -> dict[str, Any] | None:
    scoped = await candidate_stage_scope(
        session, requirement_id=task.requirement_id, kind="api", stage=STAGE
    )
    if scoped is None:
        return None
    slot = await lock_stage_content(session, chain_id=scoped[0], stage_id=scoped[1])
    if slot is None or not slot.source_candidate_id:
        return None
    if slot.invalidated_at or not slot.content or scoped[2].task_id != task.task_id:
        raise SourceClosureError("source_stale")
    row = await configuration_candidate(
        session, scoped[0], scoped[1], slot.source_candidate_id, lock=True
    )
    if row is None or row.disposition != "available" or row.content != slot.content:
        raise SourceClosureError("source_stale")
    selection = InterfaceConfigSelection.model_validate_json(slot.content)
    return {
        "schemaVersion": CONFIG_VERSION,
        "candidateId": row.candidate_id,
        "snapshotId": row.snapshot_id,
        "contentToken": slot.content_token,
        "interfaceIds": selection.interface_ids,
    }


async def lock_configured_definitions(
    session: AsyncSession, *, task: AiGenerateTask, interface_ids: list[str]
) -> tuple[RootSnapshot, list[dict[str, Any]], list[dict[str, Any]]]:
    try:
        return await lock_api_generation_source(session, task=task, interface_ids=interface_ids)
    except IncompleteRootInput as exc:
        raise SourceClosureError("source_stale") from exc
    except AppError as exc:
        if exc.code == ErrBadRequest.code:
            raise SourceClosureError("source_stale") from exc
        raise


async def lock_frozen_configured_root(
    session: AsyncSession, *, task: AiGenerateTask, source: dict[str, Any]
) -> RootSnapshot:
    ref = source.get(CONFIG_REF)
    if (
        not isinstance(ref, dict)
        or ref.get("schemaVersion") != CONFIG_VERSION
        or source.get("apiMatchContext") is not None
        or not isinstance(ref.get("interfaceIds"), list)
        or source.get("taskId") != task.task_id
        or source.get("requirementId") != task.requirement_id
        or ref["interfaceIds"] != [item["interfaceId"] for item in source.get("interfaces", [])]
    ):
        raise SourceClosureError("source_conflict")
    root, _, _ = await lock_configured_definitions(
        session, task=task, interface_ids=ref["interfaceIds"]
    )
    if root != fingerprint_root_input("api_interfaces", source):
        raise SourceClosureError("source_stale")
    return root


def configured_source_roots(
    task: AiGenerateTask, source: dict[str, Any], root: RootSnapshot
) -> tuple[RootSnapshot, ...]:
    if CONFIG_REF in source:
        return root, configuration_scope(task.task_id, task.requirement_id, task.project_id)
    return (root,)
