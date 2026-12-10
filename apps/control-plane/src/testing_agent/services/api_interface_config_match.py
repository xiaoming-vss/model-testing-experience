"""Run existing matching and publish an independent interface configuration candidate."""

# transaction-bound: a directory failure updates the stage attempt and its queue together.

import json
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.errors import ErrNotFound
from testing_agent.domain.api_dependency_graph import compile_graph
from testing_agent.domain.api_dependency_projection import project_match_graph
from testing_agent.domain.api_interface_config import (
    CONFIG_RUN,
    CONFIG_VERSION,
    MATCH_EVIDENCE_REFS,
    InterfaceConfigSelection,
    MatchEvidenceRefs,
    capture_evidence_refs,
    capture_match_details,
    interface_support_by_action,
)
from testing_agent.domain.api_interface_match import (
    CAPTURE_CAPABILITY,
    CAPTURE_MODE,
    CAPTURE_SKILL,
    COMPLETE,
    INPUT_VERSION,
    MATCH_STAGE,
    POLICY_VERSION,
    digest,
)
from testing_agent.domain.generation_chain import API_INTERFACE_CONFIG as STAGE
from testing_agent.domain.generation_root_fingerprints import IncompleteRootInput
from testing_agent.domain.generation_source_closure import SourceClosureError
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.software_repository import SoftwareRepository
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.api_interface_config import (
    active_match_attempt,
    configuration_attempt,
    has_adopted_configuration,
    legacy_interface_source_count,
)
from testing_agent.repositories.api_interface_match import (
    lock_repository_bindings,
    read_catalog,
    read_dependency_definitions,
    read_interface_summaries,
)
from testing_agent.repositories.generation_candidate_storage import (
    candidate_stage_scope,
    lock_stage_content,
)
from testing_agent.schemas.api_dependency_graph import GraphScenario, ScenarioGap
from testing_agent.schemas.api_interface_config import (
    CandidateBase,
    ConfigAttempt,
    ConfigAttemptRead,
    ConfigRun,
    CurrentBase,
    LegacyBase,
)
from testing_agent.services.api_interface_config import (
    ApiInterfaceConfig,
    local_candidate,
    require_config_write,
)
from testing_agent.services.api_interface_match import MATCH_KIND, match_error
from testing_agent.services.api_interface_match_gate import require_match_capability
from testing_agent.services.api_interface_match_source import (
    MatchInputError,
    adopted_match_sources,
    material_projection,
    material_ref,
)
from testing_agent.services.generation_current_material import lock_current_material
from testing_agent.services.generation_document_preparation import (
    lock_prepared_requirement_root,
    prepare_requirement_document,
)
from testing_agent.services.stage_storage.worker import StageWorkerTransitions


def attempt_view(attempt: AiGenerationAttempt) -> ConfigAttempt:
    result = (attempt.output_context_json or {}).get(CONFIG_RUN, {})
    status: Literal["queued", "running", "succeeded", "empty", "failed"] = (
        "queued"
        if attempt.status in {"pending", "claimed"}
        else "running"
        if attempt.status == "running"
        else "failed"
        if attempt.status != "success"
        else "succeeded"
        if result.get("candidateId")
        else "empty"
    )
    return ConfigAttempt(
        attempt_id=attempt.id,
        status=status,
        candidate_id=result.get("candidateId"),
        error_code=result.get("errorCode", "match_failed" if status == "failed" else ""),
        error_message=result.get(
            "errorMessage", "匹配未完成，请重试" if status == "failed" else ""
        ),
        warnings=result.get("warnings", []),
    )


class InterfaceConfigMatch:
    def __init__(self, configuration: ApiInterfaceConfig) -> None:
        self.config = configuration
        self.match = configuration.match
        self.session = configuration.session
        self.requirement_id = configuration.requirement_id

    async def attempt(self, attempt_id: str | None) -> ConfigAttemptRead:
        await self.config.project_id()
        row = await configuration_attempt(self.session, self.requirement_id, attempt_id)
        if attempt_id and row is None:
            raise ErrNotFound()
        return ConfigAttemptRead(attempt=attempt_view(row) if row else None)

    async def _base(
        self, request: ConfigRun, scoped: tuple[str, str, Any]
    ) -> tuple[InterfaceConfigSelection, MatchEvidenceRefs, bool]:
        if request.retry_attempt_id:
            previous = await configuration_attempt(
                self.session, self.requirement_id, request.retry_attempt_id
            )
            if previous is None:
                raise ErrNotFound()
            if attempt_view(previous).status not in {"failed", "empty"}:
                raise match_error("match_not_failed", conflict=True)
            source = (previous.input_snapshot_json or {})["source"][CONFIG_RUN]
            return (
                InterfaceConfigSelection.model_validate(source["base"]),
                source.get(MATCH_EVIDENCE_REFS, {}),
                True,
            )
        base = request.base
        if isinstance(base, LegacyBase):
            return await self.config.lock_legacy_seed(base.legacy_source), {}, True
        if isinstance(base, CandidateBase):
            row = await self.config.checked_candidate(
                scoped, base.candidate_id, base.expected_candidate_token, base.expected_attempt_id
            )
            return (
                InterfaceConfigSelection.model_validate_json(row.content),
                capture_evidence_refs(row.source_snapshot_json),
                True,
            )
        slot = await lock_stage_content(self.session, chain_id=scoped[0], stage_id=scoped[1])
        if isinstance(base, CurrentBase):
            if slot is None or (
                slot.content_token != base.expected_current_token
                and not (
                    not slot.source_candidate_id and base.expected_current_token == "uninitialized"
                )
            ):
                raise match_error("concurrent_change", conflict=True)
        if slot and slot.source_candidate_id:
            if slot.invalidated_at:
                raise match_error("source_stale", conflict=True)
            if slot.content:
                return (
                    InterfaceConfigSelection.model_validate_json(slot.content),
                    capture_evidence_refs(slot.source_snapshot_json),
                    True,
                )
        if await legacy_interface_source_count(self.session, self.requirement_id) > 1:
            raise match_error("ambiguous_legacy_source", conflict=True)
        return InterfaceConfigSelection(), {}, False

    async def start(self, request: ConfigRun) -> dict[str, Any]:
        operation = "interface-config-match"
        async with self.match.transaction("execute") as parent:
            await self.match.require_connection(request, parent)
            _, replay = await self.match.get_receipt(
                request, operation, conflict_reason="request_reused"
            )
            if replay is not None:
                return replay
            require_config_write()
            require_match_capability(CAPTURE_CAPABILITY)
        files = self.config.chain.files
        if files is None:
            raise match_error("missing_material")
        try:
            prepared = await prepare_requirement_document(
                self.session, requirement_id=self.requirement_id, files=files
            )
        except IncompleteRootInput as exc:
            raise match_error("missing_material") from exc
        finally:
            await self.session.rollback()
        async with self.match.transaction("execute") as parent:
            await self.match.require_connection(request, parent)
            signature, replay = await self.match.get_receipt(
                request, operation, conflict_reason="request_reused"
            )
            if replay is not None:
                return replay
            require_config_write()
            require_match_capability(CAPTURE_CAPABILITY)
            await self.match.ensure_task(MATCH_KIND, parent)
            match_scope = await candidate_stage_scope(
                self.session, requirement_id=self.requirement_id, kind=MATCH_KIND, stage=MATCH_STAGE
            )
            assert match_scope is not None
            if active := await active_match_attempt(self.session, match_scope[1]):
                scoped_attempt = await configuration_attempt(
                    self.session, self.requirement_id, active
                )
                metadata = {"attemptId": active} if scoped_attempt else {}
                if not scoped_attempt and (
                    legacy_run := await self.match.recoverable_run_id(active)
                ):
                    metadata["legacyMatchRunId"] = legacy_run
                raise match_error("stage_active", conflict=True, **metadata)
            scoped = await self.config.ensure_scope(parent)
            base, evidence_refs, known_base = await self._base(request, scoped)
            root = await lock_prepared_requirement_root(self.session, prepared=prepared)
            try:
                material = await lock_current_material(
                    self.session,
                    requirement_id=self.requirement_id,
                    document_root=root,
                    freeze=True,
                )
            except SourceClosureError as exc:
                if exc.reason == "pending_upstream":
                    raise match_error("missing_material") from exc
                raise
            # Profile evidence can enrich current associated repositories.
            profile: dict[str, Any] = {}
            profile_status: dict[str, dict[str, Any]] = {}
            try:
                _, profile, _, covered = await adopted_match_sources(
                    self.session,
                    requirement_id=self.requirement_id,
                    project_id=parent.project_id,
                    document_root=root,
                )
                profile_status = {
                    repo["softwareRepositoryId"]: repo
                    for repo in covered
                    if repo.get("softwareRepositoryId") and repo["status"] == "complete"
                }
            except (MatchInputError, SourceClosureError):
                pass
            bindings = await lock_repository_bindings(
                self.session, self.requirement_id, parent.project_id
            )
            repositories: dict[str, SoftwareRepository] = {}
            binding_digests = {}
            statuses = []
            for identifier, (repository, branch) in bindings.items():
                valid = bool(
                    branch.strip()
                    and repository.repository_project_id
                    and repository.repository_instance_url
                )
                if valid:
                    repositories[identifier] = repository
                binding_digest = digest(
                    [
                        repository.repository_instance_url,
                        repository.repository_project_id,
                        branch,
                        repository.base_path,
                    ]
                )
                binding_digests[identifier] = binding_digest
                statuses.append(
                    {
                        **(
                            profile_status.get(identifier)
                            or {
                                "softwareRepositoryId": identifier,
                                "name": repository.name,
                                "status": "complete" if valid else "binding_stale",
                                "bindingDigest": binding_digest,
                            }
                        ),
                    }
                )
            if not repositories:
                raise match_error("empty_repository_scope")
            blocks, items = material_projection(material)
            if len(json.dumps([blocks, items], ensure_ascii=False).encode()) > 1_000_000:
                raise match_error("material_limit_reached")
            catalog = await read_catalog(self.session, repositories, statuses)
            frozen = {
                "schemaVersion": INPUT_VERSION,
                "matchMode": CAPTURE_MODE,
                "skillName": CAPTURE_SKILL,
                "policyVersion": POLICY_VERSION,
                "materialRef": material_ref(material),
                "profileRef": profile,
                "documentAttachmentIds": [file.file_id for file in prepared.attachments],
                "materialBlocks": blocks,
                "materialItems": items,
                "repositories": statuses,
                "catalog": catalog,
                "catalogDigest": digest({"repositories": statuses, "catalog": catalog}),
                "scopeAnalysisOmittedReason": "optional_input_not_selected",
            }
            attempt = await self.match.queue_attempt(
                match_scope[2],
                MATCH_KIND,
                MATCH_STAGE,
                request,
                root,
                {
                    "requirementId": self.requirement_id,
                    "sourceType": "api_interface_match",
                    "apiMatchInput": frozen,
                    CONFIG_RUN: {
                        "schemaVersion": CONFIG_VERSION,
                        "taskId": scoped[2].task_id,
                        "base": base.model_dump(mode="json", by_alias=True),
                        "knownBase": known_base,
                        **({MATCH_EVIDENCE_REFS: evidence_refs} if evidence_refs else {}),
                        "baseRef": request.base.model_dump(mode="json", by_alias=True)
                        if request.base
                        else None,
                        "retryAttemptId": request.retry_attempt_id,
                        "repositoryBindingDigests": binding_digests,
                    },
                },
            )
            failed = not catalog and not any(item["status"] in COMPLETE for item in statuses)
            if failed:
                assert attempt.worker_task_id is not None
                message = "接口目录查询失败，请重试"
                await StageWorkerTransitions(self.session).failed(
                    attempt.stage_id, attempt.id, attempt.worker_task_id, error_message=message
                )
                attempt.output_context_json = {
                    CONFIG_RUN: {"errorCode": "repo_query_failed", "errorMessage": message}
                }
                worker = await self.session.scalar(
                    select(WorkerTask).where(
                        WorkerTask.domain == "ai", WorkerTask.task_id == attempt.worker_task_id
                    )
                )
                assert worker is not None
                worker.status, worker.error_message = "failed", message
                worker.finished_at = worker.lease_expires_at = datetime.now(UTC)
            return self.match.record_receipt(
                request,
                signature,
                {
                    "requestId": str(request.request_id),
                    "attemptId": attempt.id,
                    "status": "failed" if failed else "queued",
                    "replayed": False,
                },
            )


async def publish_interface_configuration(
    session: AsyncSession,
    attempt: AiGenerationAttempt,
    source: dict[str, Any],
    result: dict[str, Any],
) -> dict[str, Any]:
    """Promote valid matches without writing a current slot or dispatching extraction."""
    target = source[CONFIG_RUN]
    scoped = await candidate_stage_scope(
        session, requirement_id=source["requirementId"], kind="api", stage=STAGE
    )
    if scoped is None or scoped[2].task_id != target["taskId"] or not attempt.requested_by:
        raise ErrNotFound()
    requirement_id = source["requirementId"]
    base_ref = target.get("baseRef") or {}
    known_base = target.get(
        "knownBase",
        (
            base_ref.get("kind") in {"candidate", "legacy"}
            or (base_ref.get("kind") == "current" and bool(target["base"].get("interfaceIds")))
            or bool(target.get("retryAttemptId"))
        ),
    )
    if (
        not known_base
        and not await has_adopted_configuration(session, requirement_id)
        and await legacy_interface_source_count(session, requirement_id) > 1
    ):
        return {CONFIG_RUN: {"candidateId": None, "warnings": ["ambiguous_legacy_source"]}}
    frozen = source["apiMatchInput"]
    base = InterfaceConfigSelection.model_validate(target["base"])
    catalog = {row["interfaceId"]: row for row in frozen["catalog"]}
    capture = result.get("matchMode") == CAPTURE_MODE
    support, unresolved_actions = interface_support_by_action(
        result,
        frozen["catalog"],
        capture_repositories=frozen["repositories"] if capture else None,
    )
    related = set().union(*support.values())
    matched = related - set(base.excluded_interface_ids)
    task = scoped[2]
    bindings = await lock_repository_bindings(session, task.requirement_id, task.project_id)
    current = await read_interface_summaries(
        session, task.project_id, matched | set(base.interface_ids)
    )
    valid = {
        identifier
        for identifier in matched
        if identifier in current
        and current[identifier]["recordVersion"] == catalog[identifier]["recordVersion"]
        and current[identifier]["definitionDigest"] == catalog[identifier]["definitionDigest"]
        and (binding := bindings.get(current[identifier]["softwareRepositoryId"])) is not None
        and binding[1].strip()
        and provenance_matches(
            target["repositoryBindingDigests"], binding, current[identifier]["softwareRepositoryId"]
        )
    }
    warnings = []
    if unresolved_actions:
        warnings.append("direct_reference_unresolved")
    if matched - valid:
        warnings.append("catalog_changed")
    if any(row["status"] not in COMPLETE for row in frozen["repositories"]):
        warnings.append("partial_catalog")
    if set(base.interface_ids) - current.keys():
        warnings.append("base_interface_unavailable")
    if not valid and not capture:
        return {CONFIG_RUN: {"candidateId": None, "warnings": warnings}}
    retained_graph_ids = (
        {step.interface_id for scenario in base.graph.scenarios for step in scenario.steps}
        if base.graph
        else set()
    )
    merged = base.merge(valid, set(current) | retained_graph_ids)
    evidence_refs: MatchEvidenceRefs = target.get(MATCH_EVIDENCE_REFS, {})
    if capture:
        reasons, quotes = capture_match_details(result, support, valid)
        evidence_refs = {
            **{key: ref for key, ref in evidence_refs.items() if key not in reasons},
            **{
                key: {"attemptId": attempt.id, "evidenceId": quote} for key, quote in quotes.items()
            },
        }
        merged = merged.model_copy(update={"match_reasons": {**merged.match_reasons, **reasons}})
    else:
        # Only completions from old snapshots can still carry an automatic graph.
        definitions = await read_dependency_definitions(
            session, task.project_id, set(merged.interface_ids)
        )
        graph, unresolved = project_match_graph(
            base,
            result,
            frozen,
            valid & definitions.keys(),
            definitions,
            {action_id: set(roles) for action_id, roles in support.items()},
        )
        # Matching can invalidate an inherited review without making the graph malformed.
        validation, plans = compile_graph(graph, definitions, unresolved, allow_stale_reviews=True)
        structurally_invalid = {
            item.scenario_id for item in validation.scenarios if item.status == "invalid"
        }
        if structurally_invalid:
            prior = {row.scenario_id: row for row in base.graph.scenarios} if base.graph else {}
            for key in structurally_invalid:
                unresolved.setdefault(key, []).append(
                    ScenarioGap(
                        code="match_conflict", detail="新增自动关系与已保存图冲突，请人工确认"
                    )
                )
            graph.scenarios = [
                prior.get(
                    row.scenario_id, GraphScenario(scenario_id=row.scenario_id, title=row.title)
                )
                if row.scenario_id in structurally_invalid
                else row
                for row in graph.scenarios
            ]
            validation, plans = compile_graph(
                graph, definitions, unresolved, allow_stale_reviews=True
            )
        merged = merged.model_copy(
            update={
                "graph": graph,
                "validation": validation,
                "plans": plans,
                "unresolved": unresolved,
            }
        )
    candidate_id = await local_candidate(
        session,
        task=task,
        chain_id=scoped[0],
        stage_id=scoped[1],
        actor_id=attempt.requested_by,
        selection=merged,
        match_attempt_id=attempt.id,
        match_evidence_refs={
            key: ref for key, ref in evidence_refs.items() if merged.sources.get(key) == "automatic"
        },
        legacy_source=(
            LegacyBase.model_validate(base_ref).legacy_source
            if base_ref.get("kind") == "legacy"
            else None
        ),
    )
    return {CONFIG_RUN: {"candidateId": candidate_id, "warnings": warnings}}


def provenance_matches(
    frozen_digests: dict[str, str], binding: tuple[SoftwareRepository, str], identifier: str
) -> bool:
    repository, branch = binding
    actual = digest(
        [
            repository.repository_instance_url,
            repository.repository_project_id,
            branch,
            repository.base_path,
        ]
    )
    return frozen_digests.get(identifier) == actual
