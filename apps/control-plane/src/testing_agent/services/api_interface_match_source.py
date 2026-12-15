"""Verify adopted inputs and resolve server-owned API confirmation roots."""

# transaction-bound: recheck source ownership, bindings and versions under the same locks.

import json
from typing import Any, Literal, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.errors import AppError, ErrBadRequest
from testing_agent.domain.api_interface_config import CONFIG_REF
from testing_agent.domain.api_interface_match import CONTEXT_VERSION, digest
from testing_agent.domain.generation_root_fingerprints import (
    IncompleteRootInput,
    fingerprint_root_input,
)
from testing_agent.domain.generation_source_closure import RootSnapshot, SourceClosureError
from testing_agent.domain.requirement_artifacts import validate_artifact
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.api_interface import ApiInterface
from testing_agent.models.api_interface_match import (
    ApiInterfaceMatchConfirmation,
    ApiInterfaceMatchRun,
)
from testing_agent.models.generation_candidates import (
    AiGenerationCandidate,
    AiGenerationStageContent,
)
from testing_agent.models.requirement import Requirement
from testing_agent.models.software_repository import SoftwareRepository
from testing_agent.repositories.api_interface_match import (
    interface_summary,
    lock_repository_bindings,
)
from testing_agent.repositories.generation_candidate_storage import (
    candidate_stage_scope,
    lock_stage_content,
)
from testing_agent.repositories.generation_root_inputs import (
    lock_api_generation_source,
    lock_requirement_document_root,
)
from testing_agent.schemas.generation_candidates import CandidateRunRequest
from testing_agent.services.api_interface_config_source import lock_frozen_configured_root
from testing_agent.services.generation_current_material import (
    CurrentMaterial,
    lock_current_material,
)
from testing_agent.services.repository_profile_adoption import PROFILE_KIND, PROFILE_STAGE
from testing_agent.services.repository_profile_current import lock_verified_profile
from testing_agent.services.service_instance import normalize_instance_url


class MatchInputError(ValueError):
    """A safe reason to present when an adopted match input is unavailable."""


def material_ref(material: CurrentMaterial) -> dict[str, Any]:
    return {
        "candidateId": material.candidate_id,
        "snapshotId": material.snapshot_id,
        "contentToken": material.current_token,
        "contentHash": material.content_hash,
        "documentRootHash": material.document_root_hash,
    }


async def adopted_match_sources(
    session: AsyncSession,
    *,
    requirement_id: str,
    project_id: str,
    document_root: RootSnapshot,
    freeze: bool = False,
) -> tuple[CurrentMaterial, dict[str, Any], dict[str, SoftwareRepository], list[dict[str, Any]]]:
    try:
        material = await lock_current_material(
            session, requirement_id=requirement_id, document_root=document_root, freeze=freeze
        )
    except SourceClosureError as exc:
        if exc.reason == "pending_upstream":
            raise MatchInputError("missing_material") from exc
        raise
    scope = await candidate_stage_scope(
        session, requirement_id=requirement_id, kind=PROFILE_KIND, stage=PROFILE_STAGE
    )
    slot = (
        await lock_stage_content(session, chain_id=scope[0], stage_id=scope[1]) if scope else None
    )
    if slot is None or slot.source_candidate_id is None:
        raise MatchInputError("missing_profile")
    profile = await lock_verified_profile(
        session,
        requirement_id=requirement_id,
        document_root=document_root,
        source_id=slot.source_candidate_id,
    )
    previous = profile.material_ref or {}
    if any(
        previous.get(key) != value
        for key, value in material_ref(material).items()
        if key != "contentToken"
    ):
        raise MatchInputError("profile_material_changed")
    bindings = await lock_repository_bindings(session, requirement_id, project_id)
    repositories = {}
    status = []
    recorded: set[str] = set()
    remote_counts: dict[str, int] = {}
    for pin in profile.bindings:
        remote_id = str(pin.get("repositoryId"))
        remote_counts[remote_id] = remote_counts.get(remote_id, 0) + 1
    roles = {str(row["repositoryId"]): row for row in profile.profile["repositories"]}
    for pin in profile.bindings:
        repo_id = pin.get("softwareRepositoryId")
        if not isinstance(repo_id, str) or repo_id in recorded:
            raise SourceClosureError("source_unknown")
        recorded.add(repo_id)
        binding = bindings.get(repo_id)
        if not binding:
            status.append({"status": "binding_stale"})
            continue
        repository, branch = binding
        instance = normalize_instance_url(repository.repository_instance_url)
        valid = (
            bool(instance and branch and pin.get("headCommit") and repository.repository_project_id)
            and instance == normalize_instance_url(pin.get("instanceUrl") or "")
            and str(repository.repository_project_id) == str(pin.get("repositoryId"))
            and branch.strip() == pin.get("branch")
            and not pin.get("profileError")
        )
        item = {
            "softwareRepositoryId": repo_id,
            "name": repository.name,
            "status": "complete" if valid else "binding_stale",
            "bindingDigest": digest(
                {
                    "instance": instance,
                    "project": repository.repository_project_id,
                    "branch": branch,
                    "basePath": repository.base_path,
                    "head": pin.get("headCommit"),
                }
            ),
        }
        remote_id = str(pin.get("repositoryId"))
        role = roles.get(remote_id)
        if valid and role and remote_counts[remote_id] == 1:
            item["role"] = role["role"]
            item["responsibilitySummary"] = role["responsibilitySummary"][:300]
        status.append(item)
        if valid:
            repositories[repo_id] = repository
    for identifier in sorted(bindings.keys() - recorded):
        repo, _ = bindings[identifier]
        status.append(
            {"softwareRepositoryId": identifier, "name": repo.name, "status": "binding_stale"}
        )
    profile_ref = {
        "candidateId": profile.candidate_id,
        "snapshotId": profile.snapshot_id,
        "contentToken": profile.current_token,
        "contentHash": profile.content_hash,
        "bindingsDigest": digest(status),
    }
    return material, profile_ref, repositories, status


def material_projection(
    material: CurrentMaterial,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    try:
        artifact = validate_artifact(material.content, "document_extraction")
        blocks = [
            {
                "sourceBlockId": block["id"],
                "sourceId": block["sourceId"],
                "locator": block["locator"],
                "text": block["content"].get("text")
                or json.dumps(block["content"], ensure_ascii=False),
            }
            for block in artifact["materialBlocks"]
        ]
        if not blocks:
            raise MatchInputError("missing_material")
    except (TypeError, KeyError, AttributeError, ValueError) as exc:
        raise MatchInputError("missing_material") from exc
    items: list[dict[str, Any]] = []
    for function in artifact["functions"]:
        for section_no, section in enumerate(function["sections"], start=1):
            for item_no, item in enumerate(section["items"], start=1):
                items.append(
                    {
                        "itemId": f"{function['id']}:{section_no}:{item_no}",
                        "text": item["text"],
                        "sourceBlockIds": item["materialBlockIds"],
                        "basisStatus": "explicit"
                        if item["status"] == "confirmed"
                        else "needs_confirmation",
                    }
                )
    for item in artifact["questions"]:
        items.append(
            {
                "itemId": item["id"],
                "text": item["question"],
                "sourceBlockIds": item["materialBlockIds"],
                "basisStatus": "needs_confirmation",
            }
        )
    return blocks, items


async def recheck_match_inputs(
    session: AsyncSession, *, requirement_id: str, project_id: str, frozen: dict[str, Any]
) -> tuple[dict[str, SoftwareRepository], list[dict[str, Any]]]:
    try:
        document = await lock_requirement_document_root(
            session,
            requirement_id=requirement_id,
            referenced_attachment_ids=tuple(frozen["documentAttachmentIds"]),
        )
        current, profile, repositories, status = await adopted_match_sources(
            session, requirement_id=requirement_id, project_id=project_id, document_root=document
        )
        if material_ref(current) != frozen["materialRef"] or profile != frozen["profileRef"]:
            raise SourceClosureError("source_stale")
    except (IncompleteRootInput, MatchInputError) as exc:
        raise SourceClosureError("source_stale") from exc
    return repositories, status


async def lock_selected_interfaces(
    session: AsyncSession, *, task: AiGenerateTask, interface_ids: list[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    try:
        _, repositories, definitions = await lock_api_generation_source(
            session, task=task, interface_ids=interface_ids
        )
    except IncompleteRootInput as exc:
        raise SourceClosureError("source_stale") from exc
    except AppError as exc:
        if exc.code == ErrBadRequest.code:
            raise SourceClosureError("source_stale") from exc
        raise
    rows = await session.execute(
        select(ApiInterface, SoftwareRepository)
        .join(
            SoftwareRepository,
            SoftwareRepository.software_repository_id == ApiInterface.software_repository_id,
        )
        .where(
            ApiInterface.interface_id.in_(interface_ids),
            SoftwareRepository.project_id == task.project_id,
        )
        .order_by(ApiInterface.interface_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    summaries = {row.interface_id: interface_summary(row, repo) for row, repo in rows}
    if set(summaries) != set(interface_ids):
        raise SourceClosureError("source_stale")
    return repositories, definitions, summaries


async def lock_confirmed_api_source(
    session: AsyncSession, *, task: AiGenerateTask, confirmation_id: str
) -> tuple[RootSnapshot, dict[str, Any]]:
    """Load a scoped immutable confirmation and verify its live requirements."""
    requirement = await session.scalar(
        select(Requirement.requirement_id)
        .where(Requirement.requirement_id == task.requirement_id)
        .with_for_update()
    )
    if requirement is None:
        raise SourceClosureError("source_unknown")
    row = await session.scalar(
        select(ApiInterfaceMatchConfirmation)
        .join(
            ApiInterfaceMatchRun,
            ApiInterfaceMatchRun.run_id == ApiInterfaceMatchConfirmation.run_id,
        )
        .where(
            ApiInterfaceMatchRun.requirement_id == task.requirement_id,
            ApiInterfaceMatchConfirmation.confirmation_id == confirmation_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise SourceClosureError("source_unknown")
    frozen = row.snapshot_json
    source = cast(dict[str, Any], frozen["source"])
    try:
        root = fingerprint_root_input("api_match_confirmation", source)
    except IncompleteRootInput as exc:
        raise SourceClosureError("source_unknown") from exc
    if (
        source.get("taskId") != task.task_id
        or source.get("requirementId") != task.requirement_id
        or root.content_hash != row.scope_digest
        or source["apiMatchContext"].get("scopeDigest") != row.scope_digest
        or root.resource_id != confirmation_id
        or frozen["inputs"] != source["apiMatchContext"].get("inputRefs")
    ):
        raise SourceClosureError("source_unknown")
    repositories, _ = await recheck_match_inputs(
        session,
        requirement_id=task.requirement_id,
        project_id=task.project_id,
        frozen=frozen["inputs"],
    )
    context = source["apiMatchContext"]
    expected = {item["interfaceId"]: item for item in context["interfaces"].values()}
    _, _, summaries = await lock_selected_interfaces(
        session, task=task, interface_ids=sorted(expected)
    )
    for interface_id, item in expected.items():
        actual = summaries[interface_id]
        if (
            actual["recordVersion"] != item["recordVersion"]
            or actual["definitionDigest"] != item["definitionDigest"]
            or (item["automatic"] and actual["softwareRepositoryId"] not in repositories)
        ):
            raise SourceClosureError("source_stale")
    return root, source


async def lock_api_source_root(
    session: AsyncSession, *, task: AiGenerateTask, frozen_source: dict[str, Any]
) -> RootSnapshot:
    if CONFIG_REF in frozen_source:
        return await lock_frozen_configured_root(session, task=task, source=frozen_source)
    context = frozen_source.get("apiMatchContext")
    if context is None:
        if (
            frozen_source.get("taskId") != task.task_id
            or frozen_source.get("requirementId") != task.requirement_id
        ):
            raise SourceClosureError("source_unknown")
        expected = fingerprint_root_input("api_interfaces", frozen_source)
        root, _, _ = await lock_api_generation_source(
            session,
            task=task,
            interface_ids=[item["interfaceId"] for item in frozen_source["interfaces"]],
        )
        if root != expected:
            raise SourceClosureError("source_stale")
        return root
    if (
        not isinstance(context, dict)
        or context.get("schemaVersion") != CONTEXT_VERSION
        or not context.get("confirmationId")
    ):
        raise SourceClosureError("source_unknown")
    root, source = await lock_confirmed_api_source(
        session, task=task, confirmation_id=context["confirmationId"]
    )
    try:
        if fingerprint_root_input("api_match_confirmation", frozen_source) != root:
            raise SourceClosureError("source_conflict")
    except IncompleteRootInput as exc:
        raise SourceClosureError("source_unknown") from exc
    if source["apiMatchContext"] != context:
        raise SourceClosureError("source_conflict")
    return root


async def selected_stage_source(
    session: AsyncSession,
    *,
    task: AiGenerateTask,
    stage: str,
    request: CandidateRunRequest,
    kind: Literal["api", "perf"] = "api",
) -> dict[str, Any] | None:
    scope = await candidate_stage_scope(
        session, requirement_id=task.requirement_id, kind=kind, stage=stage
    )
    if scope is None:
        raise SourceClosureError("pending_upstream")
    chain_id, stage_id, _ = scope
    choice = next(
        (
            item
            for item in request.source_selections
            if item.chain_kind == kind and item.stage == stage
        ),
        None,
    )
    if choice and choice.source_kind == "candidate":
        snapshot = await session.scalar(
            select(AiGenerationCandidate.source_snapshot_json).where(
                AiGenerationCandidate.chain_id == chain_id,
                AiGenerationCandidate.stage_id == stage_id,
                AiGenerationCandidate.candidate_id == choice.candidate_id,
            )
        )
    else:
        snapshot = await session.scalar(
            select(AiGenerationStageContent.source_snapshot_json).where(
                AiGenerationStageContent.chain_id == chain_id,
                AiGenerationStageContent.stage_id == stage_id,
            )
        )
    source = snapshot.get("source") if isinstance(snapshot, dict) else None
    return source if isinstance(source, dict) else None


async def frozen_api_upstream(
    session: AsyncSession, *, task: AiGenerateTask, stage: str, request: CandidateRunRequest
) -> tuple[RootSnapshot, dict[str, Any]]:
    """Select the API branch from the persisted extraction upstream."""
    source = await selected_stage_source(
        session, task=task, stage="interface_extract", request=request
    )
    if source is None:
        raise SourceClosureError("pending_upstream")
    root = await lock_api_source_root(session, task=task, frozen_source=source)
    if stage == "generate":
        design = await selected_stage_source(
            session, task=task, stage="api_design", request=request
        )
        if design is not None and (
            design.get(CONFIG_REF) != source.get(CONFIG_REF)
            or design.get("apiMatchContext") != source.get("apiMatchContext")
            or fingerprint_root_input(
                "api_match_confirmation" if "apiMatchContext" in source else "api_interfaces",
                design,
            )
            != root
        ):
            raise SourceClosureError("source_conflict")
    return root, source
