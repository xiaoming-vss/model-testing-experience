"""Candidate reads and transactional interface configuration edits."""

# transaction-bound: configuration attempts, candidate versions and receipts share one commit.

from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.config import get_settings
from testing_agent.core.errors import ErrNotFound
from testing_agent.domain.api_interface_config import InterfaceConfigSelection, configuration_scope
from testing_agent.domain.api_interface_match import digest
from testing_agent.domain.generation_chain import API_INTERFACE_CONFIG as STAGE
from testing_agent.domain.generation_content_hash import generation_content_hash
from testing_agent.domain.generation_root_fingerprints import fingerprint_generation_basis
from testing_agent.domain.generation_source_closure import resolve_source_closure
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.generation_candidates import AiGenerationCandidate
from testing_agent.repositories.api_interface_config import (
    configuration_attempt,
    configuration_candidate,
    configuration_contents,
    current_legacy_confirmation,
    legacy_api_task,
    local_configuration_attempt,
)
from testing_agent.repositories.api_interface_match import (
    find_confirmation,
    read_interface_summaries,
)
from testing_agent.repositories.auxiliary_execution import lock_or_create_stage
from testing_agent.repositories.generation_candidate_creation import (
    CandidateProvenance,
    create_candidate_from_successful_attempt,
)
from testing_agent.repositories.generation_candidate_storage import (
    CandidateEditSnapshot,
    candidate_stage_scope,
    edit_unfrozen_candidate_if_unchanged,
)
from testing_agent.repositories.generation_current_chain import ensure_empty_slot
from testing_agent.schemas.api_interface_config import (
    ConfigCapabilities,
    ConfigCreate,
    ConfigCurrent,
    ConfigDetail,
    ConfigEdit,
    InterfaceConfigItem,
    InterfaceConfigView,
    LegacySeed,
    LegacySource,
)
from testing_agent.schemas.generation_candidates import (
    CurrentStageView,
    FrozenCandidateInput,
    FrozenRootSource,
)
from testing_agent.services.api_interface_match import ACTIVE, ApiInterfaceMatch, match_error
from testing_agent.services.generation_application_scope import GenerationParentIdentity
from testing_agent.services.generation_candidate_queries import CandidateQueries
from testing_agent.services.generation_chain import GenerationChainService


def require_config_enabled() -> None:
    if not get_settings().api_interface_match.unified_config_enabled:
        raise match_error("api_interface_config_disabled", conflict=True)


async def display_configuration(
    session: AsyncSession, project_id: str, selection: InterfaceConfigSelection
) -> InterfaceConfigView:
    summaries = await read_interface_summaries(session, project_id, set(selection.interface_ids))
    return InterfaceConfigView(
        interface_ids=selection.interface_ids,
        items=[
            InterfaceConfigItem(
                interface_id=identifier,
                source=selection.sources[identifier],
                availability="available" if row else "unavailable",
                name=row.get("name", ""),
                method=row.get("method", ""),
                path=row.get("path", ""),
                full_path=row.get("fullPath", ""),
                software_repository_id=row.get("softwareRepositoryId", ""),
                software_repository_name=row.get("softwareRepositoryName", ""),
            )
            for identifier in selection.interface_ids
            for row in [summaries.get(identifier, {})]
        ],
    )


async def local_candidate(
    session: AsyncSession,
    *,
    task: AiGenerateTask,
    chain_id: str,
    stage_id: str,
    actor_id: str,
    selection: InterfaceConfigSelection,
    parent: AiGenerationCandidate | None = None,
    edit: bool = False,
    match_attempt_id: str | None = None,
) -> str:
    """Record the local result and candidate version in the caller's transaction."""
    if parent is not None:
        snapshot = parent.source_snapshot_json
        manifest = FrozenCandidateInput.model_validate(parent.source_manifest_json)
        basis = parent.basis_hash
    else:
        root = configuration_scope(task.task_id, task.requirement_id, task.project_id)
        closure = resolve_source_closure(
            requirement_id=task.requirement_id,
            selected_snapshot_ids=(),
            required_stages=frozenset(),
            stage_snapshots=(),
            root_snapshots=(root,),
            current_root_hashes={root.key: root.content_hash},
            selected_root_ids=(root.snapshot_id,),
        )
        manifest = FrozenCandidateInput(
            generation_mode="current",
            lineage_hash=closure.lineage_hash,
            root_sources=[
                FrozenRootSource(
                    snapshot_id=root.snapshot_id,
                    resource_kind=root.resource_kind,
                    resource_id=root.resource_id,
                    content_hash=root.content_hash,
                )
            ],
        )
        source = {
            "taskId": task.task_id,
            "projectId": task.project_id,
            "requirementId": task.requirement_id,
        }
        if match_attempt_id:
            source["matchAttemptId"] = match_attempt_id
        snapshot = {"source": source, "config": {}}
        basis = fingerprint_generation_basis(
            kind="api",
            stage=STAGE,
            input_snapshot=snapshot,
            roots=(root,),
            lineage_hash=manifest.lineage_hash,
            attachment_hashes={},
        )
    content = selection.model_dump_json(by_alias=True)
    attempt = await local_configuration_attempt(
        session,
        stage_id=stage_id,
        actor_id=actor_id,
        operation="generate" if match_attempt_id else "edit",
        input_snapshot_json=snapshot,
        output_content=content,
        finished_at=datetime.now(UTC),
    )
    if edit and parent is not None:
        updated = await edit_unfrozen_candidate_if_unchanged(
            session,
            chain_id=chain_id,
            stage_id=stage_id,
            candidate_id=parent.candidate_id,
            expected_candidate_token=parent.candidate_token,
            expected_attempt_id=parent.current_attempt_id or "",
            replacement=CandidateEditSnapshot(
                attempt.id, content, "json", None, generation_content_hash(content, "json")
            ),
        )
        if updated is None:
            raise match_error("concurrent_change", conflict=True)
        return parent.candidate_id
    candidate = await create_candidate_from_successful_attempt(
        session,
        chain_id=chain_id,
        stage_id=stage_id,
        attempt_id=attempt.id,
        provenance=CandidateProvenance(
            manifest.generation_mode,
            manifest.model_dump(mode="json", by_alias=True),
            manifest.lineage_hash,
            basis,
            parent.candidate_id if parent else None,
        ),
    )
    return candidate.candidate_id


class ApiInterfaceConfig:
    def __init__(self, chain: GenerationChainService, requirement_id: str, actor_id: str) -> None:
        self.chain = chain
        self.session = chain.tasks.session
        self.requirement_id = requirement_id
        self.actor_id = actor_id
        self.queries = CandidateQueries(chain)
        self.match = ApiInterfaceMatch(chain, requirement_id, actor_id)

    async def scope(self):
        return await candidate_stage_scope(
            self.session, requirement_id=self.requirement_id, kind="api", stage=STAGE
        )

    async def ensure_scope(
        self, parent: GenerationParentIdentity
    ) -> tuple[str, str, AiGenerateTask]:
        task = await self.match.ensure_task("api", parent)
        stage, _ = await lock_or_create_stage(self.session, task.task_id, STAGE)
        scoped = await self.scope()
        if not scoped or scoped[2].task_id != task.task_id:
            raise ErrNotFound()
        await ensure_empty_slot(self.session, chain_id=scoped[0], stage_id=stage.id)
        return scoped

    async def project_id(self) -> str:
        req = await self.chain.scope(self.requirement_id, self.actor_id)
        sprint = await self.chain.tasks.get_sprint(req.sprint_id)
        if sprint is None:
            raise ErrNotFound()
        return sprint.project_id

    async def legacy(
        self, project_id: str, source: LegacySource | None = None
    ) -> tuple[LegacySeed, InterfaceConfigSelection] | None:
        bound_id = await self.chain.repository.candidate_chain_task(self.requirement_id, "api")
        task_id = source.task_id if source and source.kind == "manual_task" else bound_id
        confirmation = None
        if source is None:
            confirmation = await current_legacy_confirmation(self.session, self.requirement_id)
        elif source.kind == "confirmed_match":
            confirmation = await find_confirmation(
                self.session, self.requirement_id, source.confirmation_id or ""
            )
            if confirmation is None:
                raise ErrNotFound()
        task = await legacy_api_task(self.session, self.requirement_id, task_id=task_id)
        if source is None and (task is None or not task.interface_ids_json):
            task = await legacy_api_task(
                self.session, self.requirement_id, task_id=None, with_selection=True
            )
        if task is not None and task.project_id != project_id:
            raise ErrNotFound()
        manual = list(dict.fromkeys(task.interface_ids_json or [])) if task else []
        # Two populated legacy inputs have independent provenance.
        if source is None and manual and confirmation is not None:
            return None
        kind: Literal["manual_task", "confirmed_match"]
        if confirmation is not None:
            frozen = confirmation.snapshot_json["source"]
            task_id = frozen["taskId"]
            if not await legacy_api_task(self.session, self.requirement_id, task_id=task_id):
                return None
            context = frozen["apiMatchContext"]
            ids = list(dict.fromkeys(row["interfaceId"] for row in frozen["interfaces"]))
            automatic = {
                item["interfaceId"] for item in context["interfaces"].values() if item["automatic"]
            }
            explicit = {
                item["interfaceId"]
                for item in context.get("selections", {}).values()
                if item["origin"] != "preselected"
            }
            sources = {
                item: "automatic" if item in automatic - explicit else "manual" for item in ids
            }
            kind = "confirmed_match"
        elif task and manual:
            task_id = task.task_id
            ids, sources = manual, dict.fromkeys(manual, "manual")
            kind = "manual_task"
        else:
            return None
        selection = InterfaceConfigSelection.model_validate(
            {"interfaceIds": ids, "sources": sources}
        )
        token = digest(
            {
                "taskId": task_id,
                "confirmationId": confirmation.confirmation_id if confirmation else None,
                "selection": selection.model_dump(mode="json", by_alias=True),
            }
        )
        if source and source.expected_seed_token != token:
            raise match_error("concurrent_change", conflict=True)
        return LegacySeed(
            kind=kind,
            task_id=task_id,
            confirmation_id=confirmation.confirmation_id if confirmation else None,
            seed_token=token,
            interface_count=len(ids),
            interface_config=await display_configuration(self.session, project_id, selection),
        ), selection

    async def current(self) -> ConfigCurrent:
        project_id = await self.project_id()
        scoped = await self.scope()
        current = (
            await self.queries.current(self.requirement_id, "api", STAGE, self.actor_id)
            if scoped
            else CurrentStageView(stage=STAGE, current_token="uninitialized")
        )
        settings = get_settings().api_interface_match
        if scoped and (
            latest := await configuration_attempt(self.session, self.requirement_id, None)
        ):
            current.active = latest.status in ACTIVE
        view = None
        legacy = None
        if current.content:
            view = await display_configuration(
                self.session,
                project_id,
                InterfaceConfigSelection.model_validate_json(current.content),
            )
        elif settings.unified_config_enabled:
            legacy = await self.legacy(project_id)
        return ConfigCurrent(
            **current.model_dump(),
            interface_config=view,
            legacy_seed=legacy[0] if legacy else None,
            capabilities=ConfigCapabilities(
                unified_enabled=settings.unified_config_enabled,
                match_enabled=settings.unified_config_enabled and settings.enabled,
            ),
        )

    async def detail(self, candidate_id: str) -> ConfigDetail:
        project_id = await self.project_id()
        item = await self.queries.detail(
            self.requirement_id, "api", STAGE, candidate_id, self.actor_id
        )
        selection = InterfaceConfigSelection.model_validate_json(item.content)
        return ConfigDetail(
            **item.model_dump(),
            interface_config=await display_configuration(self.session, project_id, selection),
            interface_count=len(selection.interface_ids),
            editable=item.disposition == "available" and not (item.frozen_at or item.is_current),
        )

    async def list(self, page: int, page_size: int) -> dict[str, Any]:
        view = await self.queries.list(
            self.requirement_id, "api", STAGE, self.actor_id, page, page_size
        )
        content = await configuration_contents(
            self.session, [item.candidate_id for item in view.items]
        )
        items = []
        for item in view.items:
            raw = content.get(item.candidate_id)
            count = (
                len(InterfaceConfigSelection.model_validate_json(raw).interface_ids) if raw else 0
            )
            items.append({**item.model_dump(by_alias=True), "interfaceCount": count})
        return {**view.model_dump(by_alias=True), "items": items}

    async def checked_candidate(
        self,
        scoped: tuple[str, str, AiGenerateTask],
        candidate_id: str,
        token: str,
        attempt_id: str,
    ) -> AiGenerationCandidate:
        row = await configuration_candidate(self.session, *scoped[:2], candidate_id, lock=True)
        if row is None:
            raise ErrNotFound()
        if (
            row.candidate_token != token
            or row.current_attempt_id != attempt_id
            or row.disposition != "available"
        ):
            raise match_error("concurrent_change", conflict=True)
        return row

    async def mutate(
        self, request: ConfigCreate | ConfigEdit, *, candidate_id: str = "", derive: bool = False
    ) -> dict[str, Any]:
        operation = "derive" if derive else "patch" if candidate_id else "create"
        async with self.match.transaction("write") as parent:
            signature, replay = await self.match.get_receipt(
                request,
                f"interface-config-{operation}",
                candidate_id,
                conflict_reason="request_reused",
            )
            if replay is not None:
                return replay
            require_config_enabled()
            legacy = None
            if isinstance(request, ConfigCreate) and request.legacy_source:
                legacy = await self.legacy(parent.project_id, request.legacy_source)
                if legacy is None:
                    raise match_error("source_stale", conflict=True)
            scoped = await self.ensure_scope(parent)
            original = None
            if isinstance(request, ConfigEdit):
                original = await self.checked_candidate(
                    scoped,
                    candidate_id,
                    request.expected_candidate_token,
                    request.expected_attempt_id,
                )
                if original.frozen_at and not derive:
                    raise match_error("candidate_frozen", conflict=True)
                selection = InterfaceConfigSelection.model_validate_json(original.content)
                initial = []
            else:
                selection = legacy[1] if legacy else InterfaceConfigSelection()
                initial = request.interface_ids or []
            add = list(dict.fromkeys([*initial, *request.add_interface_ids]))
            remove = request.remove_interface_ids
            if set(add) & set(remove):
                raise match_error("invalid_selection")
            if set(remove) - set(selection.interface_ids) - set(selection.excluded_interface_ids):
                raise match_error("invalid_selection")
            asked = set(add)
            rows = await read_interface_summaries(self.session, parent.project_id, asked)
            if asked - rows.keys():
                raise match_error(
                    "interface_unavailable", conflict=True, interfaceIds=sorted(asked - rows.keys())
                )
            selection = selection.apply(add, remove)
            if len(selection.interface_ids) > 1000 or len(selection.excluded_interface_ids) > 5000:
                raise match_error("interface_config_limit")
            identifier = await local_candidate(
                self.session,
                task=scoped[2],
                chain_id=scoped[0],
                stage_id=scoped[1],
                actor_id=self.actor_id,
                selection=selection,
                parent=original,
                edit=operation == "patch",
            )
            detail = await self.detail(identifier)
            result = detail.model_dump(mode="json", by_alias=True)
            if derive:
                response = {
                    key: result[key] for key in ("candidateId", "candidateToken", "snapshotId")
                }
                response["requestId"] = str(request.request_id)
            else:
                response = {"candidate": result, "replayed": False}
            return self.match.record_receipt(request, signature, response)
