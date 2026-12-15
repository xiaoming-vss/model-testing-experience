"""Candidate reads and transactional interface configuration edits."""

# transaction-bound: configuration attempts, candidate versions and receipts share one commit.

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.config import get_settings
from testing_agent.core.errors import ErrBadRequest, ErrNotFound
from testing_agent.domain.api_interface_config import (
    CONFIG_RUN,
    MATCH_EVIDENCE_REFS,
    InterfaceConfigSelection,
    MatchEvidenceRefs,
    capture_evidence_refs,
    configuration_scope,
    interface_support_by_action,
    match_report,
)
from testing_agent.domain.api_interface_match import (
    CAPTURE_MODE,
    COMPLETE,
    digest,
    literal_reference_evidence,
)
from testing_agent.domain.generation_chain import API_INTERFACE_CONFIG as STAGE
from testing_agent.domain.generation_content_hash import generation_content_hash
from testing_agent.domain.generation_root_fingerprints import fingerprint_generation_basis
from testing_agent.domain.generation_source_closure import resolve_source_closure
from testing_agent.domain.project_policy import allows_project_action
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.api_interface_match import ApiInterfaceMatchConfirmation
from testing_agent.models.generation_candidates import AiGenerationCandidate
from testing_agent.repositories.api_interface_config import (
    configuration_adoption,
    configuration_attempt,
    configuration_candidate,
    configuration_contents,
    configuration_match_outputs,
    is_generated_configuration_version,
    latest_configuration_adopted_token,
    latest_configuration_extraction,
    legacy_api_task,
    legacy_api_task_selections,
    legacy_interface_source_count,
    local_configuration_attempt,
    page_legacy_interface_sources,
    record_configuration_update,
)
from testing_agent.repositories.api_interface_match import (
    find_confirmation,
    find_confirmations,
    read_dependency_definitions,
    read_interface_summaries,
)
from testing_agent.repositories.auxiliary_execution import lock_or_create_stage
from testing_agent.repositories.config_profile_context import read_config_profile_context
from testing_agent.repositories.generation_candidate_creation import (
    CandidateProvenance,
    create_candidate_from_successful_attempt,
)
from testing_agent.repositories.generation_candidate_storage import (
    CandidateEditSnapshot,
    candidate_stage_scope,
    edit_unfrozen_candidate_if_unchanged,
    read_current_stage,
)
from testing_agent.repositories.generation_current_chain import ensure_empty_slot
from testing_agent.schemas.api_interface_config import (
    ConfigAdoptedSource,
    ConfigCapabilities,
    ConfigContinuation,
    ConfigContinuationRead,
    ConfigCreate,
    ConfigCurrent,
    ConfigDetail,
    ConfigEdit,
    InterfaceConfigItem,
    InterfaceConfigMatchReport,
    InterfaceConfigView,
    InterfaceMatchEvidence,
    LegacySeed,
    LegacySeedList,
    LegacySeedSummary,
    LegacySource,
)
from testing_agent.schemas.generation_candidates import (
    CurrentStageView,
    FrozenCandidateInput,
    FrozenRootSource,
)
from testing_agent.services.api_dependency_graph import freeze_graph_edit
from testing_agent.services.api_interface_config_state import interface_configuration_state
from testing_agent.services.api_interface_match import ApiInterfaceMatch, match_error
from testing_agent.services.generation_application_scope import GenerationParentIdentity
from testing_agent.services.generation_candidate_queries import CandidateQueries
from testing_agent.services.generation_chain import GenerationChainService
from testing_agent.services.project_access import project_role


def require_config_write() -> None:
    """Check cutover while the caller holds the requirement write scope."""
    if not get_settings().api_interface_match.unified_config_enabled:
        raise match_error("api_interface_config_disabled", conflict=True)


def _seed(
    task_id: str,
    ids: list[str],
    automatic: set[str],
    confirmation_id: str | None = None,
    *,
    run_id: str | None = None,
) -> tuple[LegacySeedSummary, InterfaceConfigSelection]:
    selection = InterfaceConfigSelection.model_validate(
        {
            "interfaceIds": ids,
            "sources": {
                identifier: "automatic" if identifier in automatic else "manual"
                for identifier in ids
            },
        }
    )
    return LegacySeedSummary(
        kind="confirmed_match" if confirmation_id else "manual_task",
        task_id=task_id,
        confirmation_id=confirmation_id,
        run_id=run_id,
        interface_count=len(ids),
        seed_token=digest(
            {
                "taskId": task_id,
                "confirmationId": confirmation_id,
                "selection": selection.model_dump(mode="json", by_alias=True),
            }
        ),
    ), selection


def manual_seed(task_id: str, ids: list[str]) -> tuple[LegacySeedSummary, InterfaceConfigSelection]:
    return _seed(task_id, list(dict.fromkeys(ids)), set())


def confirmed_seed(
    confirmation: ApiInterfaceMatchConfirmation,
) -> tuple[LegacySeedSummary, InterfaceConfigSelection]:
    frozen = confirmation.snapshot_json["source"]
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
    return _seed(
        frozen["taskId"],
        ids,
        automatic - explicit,
        confirmation.confirmation_id,
        run_id=confirmation.run_id,
    )


def _frozen_match_attempt_id(candidate: AiGenerationCandidate | None) -> str | None:
    snapshot = candidate.source_snapshot_json if candidate is not None else None
    source = snapshot.get("source") if isinstance(snapshot, dict) else None
    match_attempt_id = source.get("matchAttemptId") if isinstance(source, dict) else None
    return match_attempt_id if isinstance(match_attempt_id, str) and match_attempt_id else None


def _frozen_match_input(attempt: AiGenerationAttempt) -> dict[str, Any]:
    snapshot = attempt.input_snapshot_json
    source = snapshot.get("source") if isinstance(snapshot, dict) else None
    frozen = source.get("apiMatchInput") if isinstance(source, dict) else None
    return frozen if isinstance(frozen, dict) else {}


async def _empty_version_from_zero_hit_capture(
    session: AsyncSession,
    requirement_id: str,
    candidate: AiGenerationCandidate | None,
    version_id: str | None,
) -> bool:
    # An edit can keep the frozen capture source while replacing the generated version.
    if candidate is None or version_id is None or version_id != candidate.origin_attempt_id:
        return False
    match_attempt_id = _frozen_match_attempt_id(candidate)
    if not match_attempt_id or not await is_generated_configuration_version(
        session, candidate.stage_id, version_id
    ):
        return False
    match = await configuration_attempt(session, requirement_id, match_attempt_id)
    if match is None or match.status != "success":
        return False
    context = match.output_context_json
    publication = context.get(CONFIG_RUN) if isinstance(context, dict) else None
    if (
        not isinstance(publication, dict)
        or publication.get("candidateId") != candidate.candidate_id
        or publication.get("warnings") != []
    ):
        return False
    frozen = _frozen_match_input(match)
    if frozen.get("matchMode") != CAPTURE_MODE:
        return False
    catalog = frozen.get("catalog")
    repositories = frozen.get("repositories")
    if (
        not match.output_content
        or not isinstance(catalog, list)
        or not isinstance(repositories, list)
        or not repositories
    ):
        return False
    try:
        if any(repo["status"] not in COMPLETE for repo in repositories):
            return False
        result = json.loads(match.output_content)
        if not isinstance(result, dict) or result.get("matchMode") != CAPTURE_MODE:
            return False
        # Use the same evidence as publication, before exclusions and live catalog checks.
        support, unresolved = interface_support_by_action(
            result, catalog, capture_repositories=repositories
        )
        actions = [action for scenario in result["scenarios"] for action in scenario["actions"]]
        if (
            unresolved
            or any(support.values())
            or support.keys() != {action["actionId"] for action in actions}
        ):
            return False
        evidence = {item["evidenceId"]: item for item in result["evidence"]}
        literals = literal_reference_evidence(evidence, {row["interfaceId"] for row in catalog})
        evidence_blocks = {item["sourceBlockId"] for item in evidence.values()}
        literal_blocks = {evidence[key]["sourceBlockId"] for key in literals}
        # The output retains action source blocks, but drops the action's evidence IDs.
        # A literal in any of its blocks can mean that the Worker skipped comparison.
        return bool(actions) and all(
            not action["references"]
            and evidence_blocks.issuperset(action["sourceBlockIds"])
            and bool(action["sourceBlockIds"])
            and literal_blocks.isdisjoint(action["sourceBlockIds"])
            for action in actions
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


async def configuration_match_report(
    session: AsyncSession,
    requirement_id: str,
    project_id: str,
    selection: InterfaceConfigSelection,
    items: list[InterfaceConfigItem],
    candidate: AiGenerationCandidate | None,
) -> InterfaceConfigMatchReport | None:
    """Project the frozen match of a generated candidate onto its live selection."""
    match_attempt_id = _frozen_match_attempt_id(candidate)
    if not match_attempt_id:
        return None
    attempt = await configuration_attempt(session, requirement_id, match_attempt_id)
    if attempt is None or not attempt.output_content:
        return None
    frozen = _frozen_match_input(attempt)
    if frozen.get("matchMode") == CAPTURE_MODE:
        return None
    try:
        result = json.loads(attempt.output_content)
    except ValueError:
        return None
    if not isinstance(result, dict) or result.get("matchMode") == CAPTURE_MODE:
        return None
    catalog = frozen.get("catalog")
    if not isinstance(catalog, list):
        return None
    support, unresolved_actions = interface_support_by_action(result, catalog)
    selected = set(selection.interface_ids)
    # Excluded interfaces stay in the lookup so the report can tell "removed"
    # apart from "definition unavailable". Assessment-only interfaces are read too:
    # the report lists them as insufficient-evidence candidates instead of only
    # counting them.
    related_ids = {identifier for roles in support.values() for identifier in roles}
    related_ids.update(
        assessment["candidateRef"]["interfaceId"]
        for match in result["actionMatches"]
        for assessment in match["assessments"]
    )
    candidate_ids = related_ids - selected
    summaries = (
        await read_interface_summaries(session, project_id, candidate_ids) if candidate_ids else {}
    )
    items_by_id: dict[str, dict[str, Any]] = {
        row.interface_id: {
            "available": row.availability == "available",
            "record_version": row.record_version,
            "definition_digest": row.definition_digest,
        }
        for row in items
    }
    items_by_id.update(
        {
            identifier: {
                "available": True,
                "record_version": row.get("recordVersion"),
                "definition_digest": row.get("definitionDigest"),
            }
            for identifier, row in summaries.items()
        }
    )
    return match_report(
        result,
        catalog,
        selection.interface_ids,
        selection.excluded_interface_ids,
        items_by_id,
        support,
        unresolved_actions,
    )


async def display_configuration(
    session: AsyncSession,
    requirement_id: str,
    project_id: str,
    selection: InterfaceConfigSelection,
    *,
    match_source: AiGenerationCandidate | None = None,
) -> InterfaceConfigView:
    summaries = await read_interface_summaries(session, project_id, set(selection.interface_ids))
    evidence = await _configuration_match_evidence(session, requirement_id, selection, match_source)
    items = [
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
            record_version=row.get("recordVersion"),
            definition_digest=row.get("definitionDigest"),
            match_reason=selection.match_reasons.get(identifier),
            match_evidence=evidence.get(identifier),
        )
        for identifier in selection.interface_ids
        for row in [summaries.get(identifier, {})]
    ]
    return InterfaceConfigView(
        interface_ids=selection.interface_ids,
        graph=selection.graph,
        validation=selection.validation,
        items=items,
        match_report=await configuration_match_report(
            session, requirement_id, project_id, selection, items, match_source
        ),
    )


async def _configuration_match_evidence(
    session: AsyncSession,
    requirement_id: str,
    selection: InterfaceConfigSelection,
    candidate: AiGenerationCandidate | None,
) -> dict[str, InterfaceMatchEvidence]:
    sources = capture_evidence_refs(candidate.source_snapshot_json if candidate else None)
    refs = {
        identifier: sources[identifier]
        for identifier in selection.interface_ids
        if selection.sources[identifier] == "automatic" and identifier in sources
    }
    outputs = await configuration_match_outputs(
        session, requirement_id, {ref["attemptId"] for ref in refs.values()}
    )
    evidence: dict[str, dict[str, Any]] = {}
    for attempt_id, raw in outputs.items():
        try:
            result = json.loads(raw)
        except ValueError:
            continue
        if isinstance(result, dict) and result.get("matchMode") == CAPTURE_MODE:
            evidence[attempt_id] = {item["evidenceId"]: item for item in result["evidence"]}
    return {
        identifier: InterfaceMatchEvidence(
            source_block_id=item["sourceBlockId"], locator=item["locator"], quote=item["quote"]
        )
        for identifier, ref in refs.items()
        if (item := evidence.get(ref["attemptId"], {}).get(ref["evidenceId"])) is not None
    }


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
    match_evidence_refs: MatchEvidenceRefs | None = None,
    legacy_source: LegacySource | None = None,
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
        source: dict[str, Any] = {
            "taskId": task.task_id,
            "projectId": task.project_id,
            "requirementId": task.requirement_id,
        }
        if legacy_source:
            source["legacySource"] = legacy_source.model_dump(
                mode="json", by_alias=True, exclude_none=True
            )
        if match_attempt_id:
            source["matchAttemptId"] = match_attempt_id
        if match_evidence_refs:
            source[MATCH_EVIDENCE_REFS] = match_evidence_refs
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


def narrow_receipt(response: dict[str, Any], request_id: str | None = None) -> dict[str, Any]:
    """Keep candidate identity and version out of a write receipt.

    Receipts recorded before the response narrowed still carry the whole candidate
    detail view, so a stored ``candidate`` is read as well. A derive receipt only
    carries the four fields its response model declares.
    """
    candidate = response.get("candidate")
    source = candidate if isinstance(candidate, dict) else response
    receipt = {key: source[key] for key in ("candidateId", "candidateToken", "snapshotId")}
    if request_id is None:
        receipt["currentAttemptId"] = source.get("currentAttemptId")
        receipt["replayed"] = bool(response.get("replayed"))
    else:
        receipt["requestId"] = request_id
    return receipt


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

    async def _project_role(self, project_id: str) -> str:
        project = await self.chain.tasks.get_project(project_id)
        if project is None:
            raise ErrNotFound()
        return await project_role(self.session, self.actor_id, project)

    async def legacy_seed_list(self, page: int, page_size: int) -> LegacySeedList:
        await self.project_id()
        total = await legacy_interface_source_count(self.session, self.requirement_id)
        entries = await self._legacy_page(offset=(page - 1) * page_size, limit=page_size)
        return LegacySeedList(
            items=[summary for summary, _ in entries],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def _legacy_page(
        self, *, offset: int, limit: int
    ) -> list[tuple[LegacySeedSummary, InterfaceConfigSelection]]:
        identities = await page_legacy_interface_sources(
            self.session, self.requirement_id, offset=offset, limit=limit
        )
        selections = await legacy_api_task_selections(
            self.session,
            self.requirement_id,
            {identifier for identifier, kind in identities if kind == "manual_task"},
        )
        confirmations = await find_confirmations(
            self.session,
            self.requirement_id,
            {identifier for identifier, kind in identities if kind == "confirmed_match"},
        )
        return [
            confirmed_seed(confirmations[identifier])
            if kind == "confirmed_match"
            else manual_seed(identifier, selections[identifier])
            for identifier, kind in identities
        ]

    async def lock_legacy_seed(self, source: LegacySource) -> InterfaceConfigSelection:
        """Validate the exact historical identity under the configuration write lock."""
        if source.kind == "confirmed_match":
            confirmation = await find_confirmation(
                self.session, self.requirement_id, source.confirmation_id or "", lock=True
            )
            if confirmation is None:
                raise ErrNotFound()
            summary, selection = confirmed_seed(confirmation)
            if confirmation.snapshot_json["source"].get(
                "requirementId"
            ) != self.requirement_id or not await legacy_api_task(
                self.session, self.requirement_id, task_id=summary.task_id, lock=True
            ):
                raise ErrNotFound()
        else:
            task = await legacy_api_task(
                self.session, self.requirement_id, task_id=source.task_id or "", lock=True
            )
            if task is None:
                raise ErrNotFound()
            if not task.interface_ids_json:
                raise match_error("source_stale", conflict=True)
            summary, selection = manual_seed(task.task_id, task.interface_ids_json)
        if source.expected_seed_token != summary.seed_token:
            raise match_error("concurrent_change", conflict=True)
        return selection

    async def current(self) -> ConfigCurrent:
        project_id = await self.project_id()
        role = await self._project_role(project_id)
        can_write = allows_project_action(role, "write")
        can_execute = allows_project_action(role, "execute")
        scoped = await self.scope()
        current = (
            await self.queries.current(self.requirement_id, "api", STAGE, self.actor_id)
            if scoped
            else CurrentStageView(stage=STAGE, current_token="uninitialized")
        )
        state = await interface_configuration_state(self.session, self.requirement_id)
        current.active = current.active or bool(state.active_match_id)
        view = None
        legacy = None
        if current.content:
            source = (
                await configuration_candidate(
                    self.session, scoped[0], scoped[1], current.candidate_id
                )
                if scoped and current.candidate_id
                else None
            )
            view = await display_configuration(
                self.session,
                self.requirement_id,
                project_id,
                InterfaceConfigSelection.model_validate_json(current.content),
                match_source=source,
            )
        elif state.legacy_source_state == "unique":
            entries = await self._legacy_page(offset=0, limit=1)
            if entries:
                summary, selection = entries[0]
                legacy = LegacySeed(
                    **summary.model_dump(),
                    interface_config=await display_configuration(
                        self.session, self.requirement_id, project_id, selection
                    ),
                )
        unified_enabled = state.unified_enabled and can_write
        return ConfigCurrent(
            **current.model_dump(),
            profile_context=await read_config_profile_context(
                self.session, self.requirement_id, project_id
            ),
            interface_config=view,
            legacy_seed=legacy,
            legacy_match_run_id=await self.match.recoverable_run_id(),
            legacy_source_state=state.legacy_source_state,
            auto_capture_blocked_reason=state.auto_capture_blocked(
                has_current=bool(current.candidate_id), can_execute=can_write and can_execute
            ),
            capabilities=ConfigCapabilities(
                unified_enabled=unified_enabled,
                match_enabled=unified_enabled and state.match_enabled and can_execute,
                dependency_graph_enabled=unified_enabled,
            ),
        )

    async def continuation(
        self, candidate_id: str | None, content_token: str | None
    ) -> ConfigContinuationRead:
        await self.project_id()
        if (candidate_id is None) != (content_token is None):
            raise ErrBadRequest()
        scoped = await self.scope()
        if scoped is None:
            if candidate_id is not None:
                raise ErrNotFound()
            return ConfigContinuationRead(continuation=None)
        exact = candidate_id is not None
        if not exact:
            current = await read_current_stage(self.session, chain_id=scoped[0], stage_id=scoped[1])
            if current is not None:
                candidate_id = current[0].source_candidate_id
                content_token = current[0].content_token
        if not candidate_id or not content_token:
            return ConfigContinuationRead(continuation=None)
        identity = await configuration_adoption(
            self.session,
            chain_id=scoped[0],
            stage_id=scoped[1],
            candidate_id=candidate_id,
            content_token=content_token,
        )
        if identity is None:
            if exact:
                raise ErrNotFound()
            return ConfigContinuationRead(continuation=None)
        adoption, candidate = identity
        extraction = await candidate_stage_scope(
            self.session, requirement_id=self.requirement_id, kind="api", stage="interface_extract"
        )
        attempt = (
            await latest_configuration_extraction(
                self.session, stage_id=extraction[1], candidate=candidate, adoption=adoption
            )
            if extraction and extraction[0] == scoped[0]
            else None
        )
        if attempt is None and not adoption.continuation_request_id:
            return ConfigContinuationRead(continuation=None)
        status = attempt[1] if attempt else "not_queued"
        code, message = {
            "not_queued": ("continuation_not_queued", "已采用，接口配置提取尚未排队，请重试"),
            "failed": ("extraction_failed", "接口配置提取失败，请重试"),
            "error": ("extraction_failed", "接口配置提取失败，请重试"),
            "canceled": ("extraction_canceled", "接口配置提取已取消，请重试"),
        }.get(status, ("", ""))
        return ConfigContinuationRead(
            continuation=ConfigContinuation(
                candidate_id=candidate_id,
                snapshot_id=candidate.snapshot_id,
                content_token=content_token,
                attempt_id=attempt[0] if attempt else None,
                error_code=code,
                error_message=message,
            )
        )

    async def detail(self, candidate_id: str) -> ConfigDetail:
        project_id = await self.project_id()
        item = await self.queries.detail(
            self.requirement_id, "api", STAGE, candidate_id, self.actor_id
        )
        selection = InterfaceConfigSelection.model_validate_json(item.content)
        adopted_token = (
            await latest_configuration_adopted_token(
                self.session, candidate_id, item.current_attempt_id
            )
            if item.frozen_at and item.disposition == "available" and item.current_attempt_id
            else None
        )
        scoped = await self.scope()
        source = (
            await configuration_candidate(self.session, scoped[0], scoped[1], candidate_id)
            if scoped
            else None
        )
        return ConfigDetail(
            **item.model_dump(),
            interface_config=await display_configuration(
                self.session,
                self.requirement_id,
                project_id,
                selection,
                match_source=source,
            ),
            interface_count=len(selection.interface_ids),
            empty_from_capture=(
                not selection.interface_ids
                and await _empty_version_from_zero_hit_capture(
                    self.session, self.requirement_id, source, item.current_attempt_id
                )
            ),
            editable=(
                item.disposition == "available"
                and not (item.frozen_at or item.is_current)
                and get_settings().api_interface_match.unified_config_enabled
                and allows_project_action(await self._project_role(project_id), "write")
            ),
            adopted_source=ConfigAdoptedSource(
                candidate_id=candidate_id, content_token=adopted_token
            )
            if adopted_token
            else None,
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
                return narrow_receipt(replay, str(request.request_id) if derive else None)
            require_config_write()
            legacy = None
            if isinstance(request, ConfigCreate) and request.legacy_source:
                legacy = await self.lock_legacy_seed(request.legacy_source)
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
                selection = legacy if legacy is not None else InterfaceConfigSelection()
                initial = request.interface_ids or []
            add = list(dict.fromkeys([*initial, *request.add_interface_ids]))
            remove = request.remove_interface_ids
            if set(add) & set(remove):
                raise match_error("invalid_selection")
            if set(remove) - set(selection.interface_ids) - set(selection.excluded_interface_ids):
                raise match_error("invalid_selection")
            asked = {
                identifier for identifier in add if selection.sources.get(identifier) != "manual"
            }
            rows = await read_interface_summaries(self.session, parent.project_id, asked)
            if asked - rows.keys():
                raise match_error(
                    "interface_unavailable", conflict=True, interfaceIds=sorted(asked - rows.keys())
                )
            updated = selection.apply(add, remove)
            graph = request.graph if request.graph is not None else updated.graph
            if graph is not None:
                definitions = await read_dependency_definitions(
                    self.session,
                    parent.project_id,
                    {
                        step.interface_id
                        for scenario in graph.scenarios
                        for step in scenario.steps
                        if step.interface_id in updated.interface_ids
                    },
                )
                updated = freeze_graph_edit(updated, request.graph, definitions)
                if len(updated.model_dump_json(by_alias=True).encode()) > 2_000_000:
                    raise match_error("interface_config_limit")
            if operation == "patch" and updated == selection:
                identifier = candidate_id
            else:
                if len(updated.interface_ids) > 1000 or len(updated.excluded_interface_ids) > 5000:
                    raise match_error("interface_config_limit")
                identifier = await local_candidate(
                    self.session,
                    task=scoped[2],
                    chain_id=scoped[0],
                    stage_id=scoped[1],
                    actor_id=self.actor_id,
                    selection=updated,
                    parent=original,
                    edit=operation == "patch",
                    legacy_source=request.legacy_source
                    if isinstance(request, ConfigCreate)
                    else None,
                )
                await record_configuration_update(self.session, self.requirement_id)
            row = await configuration_candidate(self.session, scoped[0], scoped[1], identifier)
            if row is None:
                raise ErrNotFound()
            # The write receipt carries only what the next guarded write needs; the
            # candidate detail is a separate read so the projection is not serialized twice.
            receipt = narrow_receipt(
                {
                    "candidateId": row.candidate_id,
                    "candidateToken": row.candidate_token,
                    "snapshotId": row.snapshot_id,
                    "currentAttemptId": row.current_attempt_id,
                    "replayed": False,
                },
                str(request.request_id) if derive else None,
            )
            return self.match.record_receipt(request, signature, receipt)
