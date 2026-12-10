"""Browser workflow for a requirement's automatic API interface matching."""

# transaction-bound: authorization, draft, stage locks and receipt must share one transaction.

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, cast
from uuid import uuid4

from sqlalchemy import select

from testing_agent.core.errors import AppError, ErrBadRequest, ErrNotFound
from testing_agent.core.sid import new_id
from testing_agent.db.savepoint import ensure_outer_transaction
from testing_agent.domain.ai_tasks import task_type_for
from testing_agent.domain.api_interface_match import (
    CAPTURE_MODE,
    COMPLETE,
    CONTEXT_VERSION,
    INPUT_VERSION,
    MATCH_CAPABILITY,
    MATCH_STAGE,
    MATCH_TYPE,
    POLICY_VERSION,
    action_alignment,
    digest,
    direct_matches,
    preselection,
    truncated_action_status,
)
from testing_agent.domain.generation_chain import initial_stage_names
from testing_agent.domain.generation_root_fingerprints import (
    IncompleteRootInput,
    fingerprint_root_input,
)
from testing_agent.domain.generation_source_closure import RootSnapshot, SourceClosureError
from testing_agent.domain.project_policy import ProjectAction
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.api_interface_match import (
    ApiInterfaceMatchConfirmation,
    ApiInterfaceMatchReceipt,
    ApiInterfaceMatchRun,
)
from testing_agent.models.generation_candidates import AiGenerationCandidate
from testing_agent.models.software_repository import SoftwareRepository
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.api_interface_config import has_adopted_configuration
from testing_agent.repositories.api_interface_match import (
    find_confirmation,
    find_run,
    read_catalog,
    read_direct_references,
    read_extraction_attempt,
    read_interface_summaries,
    read_match_recovery_status,
    run_output,
)
from testing_agent.repositories.auxiliary_execution import lock_or_create_stage
from testing_agent.repositories.generation_candidate_storage import (
    candidate_stage_scope,
    lock_stage_content,
    replace_current_if_unchanged,
)
from testing_agent.repositories.generation_current_chain import (
    bind_current_chain,
    ensure_empty_slot,
)
from testing_agent.schemas.api_interface_match import (
    ConfirmMatch,
    MatchCommand,
    RetryExtraction,
    RetryMatch,
    Selection,
    StartMatch,
    UpdateSelection,
)
from testing_agent.schemas.generation_candidates import CandidateRunRequest
from testing_agent.schemas.requirement_design import DesignKind
from testing_agent.services.api_interface_match_gate import require_match_capability
from testing_agent.services.api_interface_match_source import (
    MatchInputError,
    adopted_match_sources,
    lock_confirmed_api_source,
    lock_selected_interfaces,
    material_projection,
    material_ref,
    recheck_match_inputs,
)
from testing_agent.services.generation_application_scope import (
    GenerationApplicationScope,
    GenerationParentIdentity,
)
from testing_agent.services.generation_candidate_dispatch import dispatch_candidate_stage
from testing_agent.services.generation_chain import GenerationChainService
from testing_agent.services.generation_document_preparation import (
    lock_prepared_requirement_root,
    prepare_requirement_document,
)
from testing_agent.services.personal_authorization import require_personal_connection
from testing_agent.services.stage_storage.worker import StageWorkerTransitions

MATCH_KIND = cast(DesignKind, MATCH_TYPE)
ACTIVE = {"pending", "claimed", "running"}


def match_error(reason: str, *, conflict: bool = False, **data: Any) -> AppError:
    code = 409 if conflict else 400
    return AppError(code, "接口匹配操作未完成", code, {"reason": reason, **data})


def frozen_input(attempt: AiGenerationAttempt) -> dict[str, Any]:
    return (attempt.input_snapshot_json or {})["source"]["apiMatchInput"]


def matches_by_action(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {match["actionId"]: match for match in result["actionMatches"]}


def actions_by_id(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        action["actionId"]: action
        for scenario in result["scenarios"]
        for action in scenario["actions"]
    }


def draft(
    run: ApiInterfaceMatchRun, result: dict[str, Any], frozen: dict[str, Any]
) -> dict[str, Any]:
    catalog = {item["interfaceId"]: item for item in frozen["catalog"]}
    selections: dict[str, dict[str, Any] | None] = {}
    evidence = {item["evidenceId"]: item for item in result["evidence"]}
    matches = matches_by_action(result)
    for scenario in result["scenarios"]:
        for action in scenario["actions"]:
            match = matches[action["actionId"]]
            ref = preselection(
                action,
                scenario,
                match,
                result["coverageGaps"],
                evidence,
                frozen["catalog"],
                frozen["repositories"],
            )
            if ref:
                selections[action["actionId"]] = {
                    **ref,
                    "definitionDigest": catalog[ref["interfaceId"]]["definitionDigest"],
                    "origin": "preselected",
                }
            elif match.pop("preselectedRef", None):
                match["matchStatus"] = "needs_choice"
    carry = run.draft_json.get("carry", {})
    if carry:
        for action_id, identity in action_alignment(result, frozen["materialBlocks"]).items():
            if identity in carry:
                selection = carry[identity]
                if selection is not None:
                    assessed = matches[action_id]["assessments"]
                    origin = (
                        "candidate"
                        if any(
                            item["candidateRef"]["interfaceId"] == selection["interfaceId"]
                            for item in assessed
                        )
                        else "manual_supplement"
                    )
                    selection = {**selection, "origin": origin}
                selections[action_id] = selection
    for action_id, selection in run.draft_json.get("selections", {}).items():
        if (
            selection is None
            or selection["origin"] != "preselected"
            or selections.get(action_id) == selection
        ):
            selections[action_id] = selection
    return {
        "selections": selections,
        "repositoryReviews": dict(run.draft_json.get("repositoryReviews", {})),
    }


def coverage_token(frozen: dict[str, Any], candidate_id: str) -> str | None:
    if frozen["repositories"] and all(
        item["status"] in COMPLETE for item in frozen["repositories"]
    ):
        return None
    return digest({"catalogDigest": frozen["catalogDigest"], "candidateId": candidate_id})


def eligible_scenarios(
    result: dict[str, Any],
    chosen: dict[str, Any],
    token: str | None,
    *,
    scope: set[str] | None = None,
) -> list[str]:
    selections = chosen["selections"]
    active = {
        item["scenarioId"]: {
            action["actionId"] for action in item["actions"] if selections.get(action["actionId"])
        }
        for item in result["scenarios"]
        if (scope is None or item["scenarioId"] in scope)
        and all(
            selections.get(action["actionId"]) for action in item["actions"] if action["required"]
        )
        and (token is None or chosen["repositoryReviews"].get(item["scenarioId"]) == token)
    }
    edges = [edge for item in result["scenarios"] for edge in item["dependencies"]]
    while True:
        selected = set().union(*active.values())
        missing = {edge["toActionId"] for edge in edges if edge["fromActionId"] not in selected}
        closed = {key: ids for key, ids in active.items() if ids and not missing & ids}
        if len(closed) == len(active):
            return list(closed)
        active = closed


class ApiInterfaceMatch:
    def __init__(self, chain: GenerationChainService, requirement_id: str, actor_id: str) -> None:
        self.chain = chain
        self.session = chain.tasks.session
        self.requirement_id = requirement_id
        self.actor_id = actor_id

    @asynccontextmanager
    async def transaction(self, action: ProjectAction) -> AsyncIterator[GenerationParentIdentity]:
        scope = GenerationApplicationScope(self.chain, action=action)
        try:
            parent = await scope.authorize(self.requirement_id, self.actor_id)
            await self.session.rollback()
            if action != "read":
                await self.session.run_sync(ensure_outer_transaction, write=True)
            await scope.lock_parents(self.requirement_id, self.actor_id, parent)
            yield parent
            await self.session.commit()
        except MatchInputError as exc:
            await self.session.rollback()
            raise match_error(str(exc)) from exc
        except (SourceClosureError, IncompleteRootInput) as exc:
            await self.session.rollback()
            raise match_error("source_stale", conflict=True) from exc
        except Exception:
            await self.session.rollback()
            raise

    async def require_connection(
        self, request: StartMatch, parent: GenerationParentIdentity
    ) -> None:
        await self.chain.access.ensure_project_access(
            self.actor_id, parent.project_id, action="execute"
        )
        await require_personal_connection(
            self.session, self.actor_id, "llm", request.connection_id, parent.project_id, lock=True
        )

    async def get_receipt(
        self,
        request: MatchCommand,
        operation: str,
        resource_id: str = "",
        *,
        conflict_reason: str = "request_id_conflict",
    ) -> tuple[str, dict[str, Any] | None]:
        signature = digest(
            {
                "actor": self.actor_id,
                "operation": operation,
                "resourceId": resource_id,
                "request": request.model_dump(mode="json", by_alias=True),
            }
        )
        row = await self.session.get(
            ApiInterfaceMatchReceipt,
            (self.requirement_id, str(request.request_id)),
            with_for_update=True,
            populate_existing=True,
        )
        if row is None:
            return signature, None
        if row.signature != signature:
            raise match_error(conflict_reason, conflict=True)
        response = {**row.response_json, "replayed": True}
        if operation in {"confirm", "retry-extraction"} and "runId" not in response:
            confirmation = await find_confirmation(
                self.session, self.requirement_id, response["confirmationId"]
            )
            if confirmation is not None:
                response.update(
                    self._confirmation_receipt_identity(
                        request, confirmation.run_id, confirmation.candidate_id
                    )
                )
        return signature, response

    def _confirmation_receipt_identity(
        self, request: MatchCommand, run_id: str, candidate_id: str
    ) -> dict[str, str]:
        return {
            "requirementId": self.requirement_id,
            "requestId": str(request.request_id),
            "runId": run_id,
            "candidateId": candidate_id,
        }

    def record_receipt(
        self, request: MatchCommand, signature: str, response: dict[str, Any]
    ) -> dict[str, Any]:
        self.session.add(
            ApiInterfaceMatchReceipt(
                requirement_id=self.requirement_id,
                request_id=str(request.request_id),
                signature=signature,
                response_json=response,
            )
        )
        return response

    async def ensure_task(
        self, kind: DesignKind, parent: GenerationParentIdentity
    ) -> AiGenerateTask:
        stage_name = initial_stage_names(kind)[0]
        scope = await candidate_stage_scope(
            self.session, requirement_id=self.requirement_id, kind=kind, stage=stage_name
        )
        if scope:
            return scope[2]
        requirement = await self.chain.tasks.get_requirement_for_update(self.requirement_id)
        if requirement is None:
            raise ErrNotFound()
        task = AiGenerateTask(
            task_id=new_id(),
            task_type=task_type_for(kind),
            project_id=parent.project_id,
            sprint_id=parent.sprint_id,
            requirement_id=self.requirement_id,
            creator_user_id=self.actor_id,
            source_type="interface_library",
            name=requirement.name[:95] + (" · 接口匹配" if kind == MATCH_KIND else " · API 测试"),
            source_content="",
        )
        self.session.add(task)
        await self.session.flush()
        chain = await bind_current_chain(
            self.session, task_id=task.task_id, requirement_id=self.requirement_id, kind=kind
        )
        for name in initial_stage_names(kind):
            stage, _ = await lock_or_create_stage(self.session, task.task_id, name)
            await ensure_empty_slot(self.session, chain_id=chain.chain_id, stage_id=stage.id)
        return task

    async def _run(self, run_id: str, *, latest: bool = False) -> ApiInterfaceMatchRun:
        run = await find_run(self.session, self.requirement_id, run_id, lock=True)
        if run is None:
            raise ErrNotFound()
        if latest:
            current = await find_run(self.session, self.requirement_id, lock=True)
            if current is None or current.run_id != run_id:
                raise match_error("superseded", conflict=True)
        return run

    @staticmethod
    def _reject_editable_start(
        latest: ApiInterfaceMatchRun,
        candidate: AiGenerationCandidate | None,
        confirmed: ApiInterfaceMatchConfirmation | None,
    ) -> None:
        if confirmed is None and candidate is not None and candidate.disposition == "available":
            raise match_error("editable_run_exists", conflict=True, runId=latest.run_id)

    async def recoverable_run_id(self, active_attempt_id: str | None = None) -> str | None:
        """Read a recoverable old run within an already authorized requirement."""
        state = await read_match_recovery_status(
            self.session, self.requirement_id, active_attempt_id
        )
        if state is None:
            return None
        run_id, status, candidate_disposition, confirmed = state
        if confirmed is None and (
            status in ACTIVE or (status == "success" and candidate_disposition == "available")
        ):
            return run_id
        return None

    async def start(self, request: StartMatch, previous_id: str | None = None) -> dict[str, Any]:
        require_match_capability(MATCH_CAPABILITY)
        async with self.transaction("execute") as parent:
            await self.require_connection(request, parent)
            signature, replay = await self.get_receipt(request, "start", previous_id or "")
            if replay is not None:
                return replay
            if previous_id is None:
                if await has_adopted_configuration(self.session, self.requirement_id):
                    raise match_error("interface_config_adopted", conflict=True)
                latest = await find_run(self.session, self.requirement_id, lock=True)
                if latest is not None:
                    _, candidate, confirmed = await run_output(self.session, latest, lock=True)
                    self._reject_editable_start(latest, candidate, confirmed)
        if self.chain.files is None:
            raise match_error("missing_material")
        try:
            prepared = await prepare_requirement_document(
                self.session, requirement_id=self.requirement_id, files=self.chain.files
            )
        except IncompleteRootInput as exc:
            raise match_error("missing_material") from exc
        finally:
            await self.session.rollback()
        async with self.transaction("execute") as parent:
            await self.require_connection(request, parent)
            signature, replay = await self.get_receipt(request, "start", previous_id or "")
            if replay is not None:
                return replay
            if previous_id is None and await has_adopted_configuration(
                self.session, self.requirement_id
            ):
                raise match_error("interface_config_adopted", conflict=True)
            latest = await find_run(self.session, self.requirement_id, lock=True)
            if previous_id and (latest is None or latest.run_id != previous_id):
                await self._run(previous_id, latest=True)
            carry: dict[str, Any] = {}
            carry_action_ids: dict[str, str | None] = {}
            if latest is not None:
                attempt, earlier_candidate, confirmed = await run_output(
                    self.session, latest, lock=True
                )
                if attempt.status in ACTIVE:
                    raise match_error("stage_active", conflict=True)
                if previous_id is None:
                    self._reject_editable_start(latest, earlier_candidate, confirmed)
                if (
                    isinstance(request, RetryMatch)
                    and request.reason == "match_failed"
                    and attempt.status == "success"
                ):
                    raise match_error("match_not_failed", conflict=True)
                if (
                    previous_id
                    and earlier_candidate
                    and (isinstance(request, RetryMatch) and request.reason == "refresh_sources")
                ):
                    earlier = json.loads(earlier_candidate.content)
                    align = action_alignment(earlier, frozen_input(attempt)["materialBlocks"])
                    choices = draft(latest, earlier, frozen_input(attempt))["selections"]
                    choices = {
                        action_id: selected
                        for action_id, selected in choices.items()
                        if selected is None or selected["origin"] != "preselected"
                    }
                    carry_action_ids = {action_id: align.get(action_id) for action_id in choices}
                    carry = {
                        align[action_id]: selected
                        for action_id, selected in choices.items()
                        if action_id in align
                    }
            root = await lock_prepared_requirement_root(self.session, prepared=prepared)
            material, profile, repositories, status = await adopted_match_sources(
                self.session,
                requirement_id=self.requirement_id,
                project_id=parent.project_id,
                document_root=root,
                freeze=True,
            )
            blocks, items = material_projection(material)
            if len(json.dumps([blocks, items], ensure_ascii=False).encode()) > 1_000_000:
                raise match_error("material_limit_reached")
            catalog = await read_catalog(self.session, repositories, status)
            if not repositories:
                raise match_error("empty_repository_scope")
            failed_catalog = not catalog and all(
                item["status"] in {"failed", "binding_stale"} for item in status
            )
            frozen = {
                "schemaVersion": INPUT_VERSION,
                "skillName": "mtx-match-api-interfaces",
                "policyVersion": POLICY_VERSION,
                "materialRef": material_ref(material),
                "profileRef": profile,
                "documentAttachmentIds": [file.file_id for file in prepared.attachments],
                "materialBlocks": blocks,
                "materialItems": items,
                "repositories": status,
                "catalog": catalog,
                "catalogDigest": digest({"repositories": status, "catalog": catalog}),
                "scopeAnalysisOmittedReason": "optional_input_not_selected",
            }
            task = await self.ensure_task(MATCH_KIND, parent)
            # The browser receipt owns idempotency, while the stage owns the queue identity.
            dispatched = await self.queue_attempt(
                task,
                MATCH_KIND,
                MATCH_STAGE,
                request,
                root,
                {
                    "requirementId": self.requirement_id,
                    "sourceType": MATCH_TYPE,
                    "apiMatchInput": frozen,
                },
            )
            run_id = dispatched.id
            if failed_catalog:
                worker_id = dispatched.worker_task_id
                assert worker_id is not None
                message = "接口目录查询失败"
                await StageWorkerTransitions(self.session).failed(
                    dispatched.stage_id,
                    run_id,
                    worker_id,
                    error_message=message,
                )
                worker = await self.session.scalar(
                    select(WorkerTask).where(
                        WorkerTask.domain == "ai", WorkerTask.task_id == worker_id
                    )
                )
                assert worker is not None
                worker.status = "failed"
                worker.error_message = message
                worker.finished_at = dispatched.finished_at
                worker.lease_expires_at = dispatched.finished_at
            self.session.add(
                ApiInterfaceMatchRun(
                    run_id=run_id,
                    requirement_id=self.requirement_id,
                    previous_run_id=previous_id,
                    draft_json={"carry": carry, "carryActionIds": carry_action_ids}
                    if carry_action_ids
                    else {},
                )
            )
            result = {
                "runId": run_id,
                "attemptId": run_id,
                "status": "failed" if failed_catalog else "queued",
                "replayed": False,
            }
            if previous_id:
                result["previousRunId"] = previous_id
            return self.record_receipt(request, signature, result)

    async def queue_attempt(
        self,
        task: AiGenerateTask,
        kind: DesignKind,
        stage: str,
        request: StartMatch,
        root: RootSnapshot,
        source: dict[str, Any],
    ) -> AiGenerationAttempt:
        try:
            response = await dispatch_candidate_stage(
                self.session,
                task=task,
                kind=kind,
                stage=stage,
                actor_id=self.actor_id,
                request=CandidateRunRequest(
                    connection_id=request.connection_id, request_id=uuid4()
                ),
                source=source,
                current_root_hashes={root.key: root.content_hash},
                direct_roots=(root,),
            )
        except AppError as exc:
            if exc.code == ErrBadRequest.code:
                raise match_error("stage_active", conflict=True) from exc
            raise
        return response.attempt

    async def read(self, run_id: str | None) -> dict[str, Any] | None:
        async with self.transaction("read") as parent:
            run = await find_run(self.session, self.requirement_id, run_id)
            if run is None:
                if run_id is not None:
                    raise ErrNotFound()
                return None
            attempt, candidate, confirmed = await run_output(self.session, run)
            frozen = frozen_input(attempt)
            latest = await find_run(self.session, self.requirement_id)
            extraction_scope = (
                await candidate_stage_scope(
                    self.session,
                    requirement_id=self.requirement_id,
                    kind="api",
                    stage="interface_extract",
                )
                if confirmed
                else None
            )
            freshness = (
                "superseded"
                if latest and latest.run_id != run.run_id and not confirmed
                else "current"
            )
            repositories: dict[str, SoftwareRepository] = {}
            if freshness == "current":
                try:
                    repositories, _ = await recheck_match_inputs(
                        self.session,
                        requirement_id=self.requirement_id,
                        project_id=parent.project_id,
                        frozen=frozen,
                    )
                    if confirmed:
                        if not extraction_scope:
                            raise SourceClosureError("source_unknown")
                        await lock_confirmed_api_source(
                            self.session,
                            task=extraction_scope[2],
                            confirmation_id=confirmed.confirmation_id,
                        )
                except SourceClosureError:
                    freshness = "needs_review"
            status = (
                "confirmed"
                if confirmed
                else "awaiting_confirmation"
                if candidate
                else "queued"
                if attempt.status == "pending"
                else "running"
                if attempt.status in ACTIVE
                else "failed"
            )
            view: dict[str, Any] = {
                "runId": run.run_id,
                "attemptId": attempt.id,
                "previousRunId": run.previous_run_id,
                "status": status,
                "freshness": freshness,
                "repositories": frozen["repositories"],
                "invalidations": [{"reason": "source_stale"}]
                if freshness == "needs_review"
                else [],
            }
            if attempt.status not in ACTIVE and not candidate:
                view["failureReason"] = (
                    "repo_query_failed"
                    if not frozen["catalog"]
                    and all(
                        item["status"] in {"failed", "binding_stale"}
                        for item in frozen["repositories"]
                    )
                    else "match_failed"
                )
            if candidate:
                result = json.loads(candidate.content)
                if result.pop("matchMode", None) == CAPTURE_MODE and not confirmed:
                    freshness = view["freshness"] = "needs_review"
                    view["invalidations"] = [{"reason": "source_stale"}]
                for match in result["actionMatches"]:
                    if action_status := truncated_action_status(match):
                        match["matchStatus"] = action_status
                chosen = draft(run, result, frozen)
                token = coverage_token(frozen, candidate.candidate_id)
                selected = chosen["selections"]
                stale = await self._selection_invalidations(
                    parent.project_id,
                    chosen,
                    result,
                    repositories if freshness == "current" and not confirmed else {},
                )
                earlier = run.draft_json.get("carryActionIds", {})
                if earlier:
                    aligned = set(action_alignment(result, frozen["materialBlocks"]).values())
                    view["invalidations"].extend(
                        {"previousActionId": action_id, "reason": "action_alignment_changed"}
                        for action_id, identity in earlier.items()
                        if identity not in aligned
                    )
                view["invalidations"].extend(stale.values())
                if stale and freshness == "current":
                    view["freshness"] = "needs_review"
                eligible = {
                    **chosen,
                    "selections": {
                        action: selection
                        for action, selection in selected.items()
                        if action not in stale
                    },
                }
                view.update(
                    {
                        **result,
                        **chosen,
                        "candidateId": candidate.candidate_id,
                        "candidateVersion": candidate.candidate_token,
                        "draftRevision": run.draft_revision,
                        "catalog": frozen["catalog"],
                        "coverageToken": token,
                        "eligibleScenarioIds": eligible_scenarios(result, eligible, token)
                        if freshness == "current"
                        else [],
                    }
                )
            if confirmed:
                view["confirmation"] = {
                    "confirmationId": confirmed.confirmation_id,
                    "scopeDigest": confirmed.scope_digest,
                    "extractionAttemptId": confirmed.first_attempt_id,
                    "latestExtractionAttempt": (
                        await read_extraction_attempt(
                            self.session,
                            requirement_id=self.requirement_id,
                            chain_id=extraction_scope[0],
                            stage_id=extraction_scope[1],
                            confirmation_id=confirmed.confirmation_id,
                        )
                        if extraction_scope
                        else None
                    ),
                }
            return view

    async def _selection_invalidations(
        self,
        project_id: str,
        chosen: dict[str, Any],
        result: dict[str, Any],
        repositories: dict[str, SoftwareRepository],
    ) -> dict[str, dict[str, Any]]:
        selected = chosen["selections"]
        summaries = await read_interface_summaries(
            self.session,
            project_id,
            {item["interfaceId"] for item in selected.values() if item is not None},
        )
        stale: dict[str, dict[str, Any]] = {}
        for action_id, selection in selected.items():
            if selection is None:
                continue
            current = summaries.get(selection["interfaceId"])
            if current is None:
                stale[action_id] = {"actionId": action_id, "reason": "interface_unavailable"}
            elif any(
                selection[key] != current[key] for key in ("recordVersion", "definitionDigest")
            ):
                stale[action_id] = {
                    "actionId": action_id,
                    "reason": "interface_version_changed",
                    "interfaceId": current["interfaceId"],
                    "expectedVersion": selection["recordVersion"],
                    "actualVersion": current["recordVersion"],
                }
            elif not current["generatable"]:
                stale[action_id] = {"actionId": action_id, "reason": "unsupported_definition"}
        direct = {
            action_id: selected[action_id]["interfaceId"]
            for action_id, selection in selected.items()
            if repositories
            and selection
            and selection["origin"] == "preselected"
            and action_id not in stale
        }
        if direct:
            actions = actions_by_id(result)
            evidence = {item["evidenceId"]: item for item in result["evidence"]}
            catalog = await read_direct_references(
                self.session,
                repositories,
                [ref for action_id in direct for ref in actions[action_id]["references"]],
            )
            for action_id, identifier in direct.items():
                if direct_matches(actions[action_id], evidence, catalog) != {identifier}:
                    stale[action_id] = {"actionId": action_id, "reason": "direct_reference_changed"}
        return stale

    async def _editable(
        self, run_id: str, expected_revision: int
    ) -> tuple[ApiInterfaceMatchRun, AiGenerationCandidate, dict[str, Any], dict[str, Any]]:
        run = await self._run(run_id, latest=True)
        attempt, candidate, confirmed = await run_output(self.session, run, lock=True)
        if not candidate or confirmed or candidate.disposition != "available":
            raise match_error("draft_unavailable", conflict=True)
        if run.draft_revision != expected_revision:
            raise match_error(
                "draft_revision_conflict", conflict=True, draftRevision=run.draft_revision
            )
        result = json.loads(candidate.content)
        if result.get("matchMode") == CAPTURE_MODE:
            raise match_error("draft_unavailable", conflict=True)
        return run, candidate, result, frozen_input(attempt)

    async def update_selection(self, run_id: str, request: UpdateSelection) -> dict[str, Any]:
        require_match_capability(MATCH_CAPABILITY)
        async with self.transaction("write") as parent:
            signature, replay = await self.get_receipt(request, "selection", run_id)
            if replay is not None:
                return replay
            run, candidate, result, frozen = await self._editable(
                run_id, request.expected_draft_revision
            )
            repositories, _ = await recheck_match_inputs(
                self.session,
                requirement_id=self.requirement_id,
                project_id=parent.project_id,
                frozen=frozen,
            )
            chosen = draft(run, result, frozen)
            by_action = matches_by_action(result)
            ids = [item.action_id for item in request.changes]
            if len(set(ids)) != len(ids) or not set(ids) <= by_action.keys():
                raise match_error("unknown_or_duplicate_action")
            selected_ids = sorted(
                {item.selection.interface_id for item in request.changes if item.selection}
            )
            summaries: dict[str, Any] = {}
            if selected_ids:
                task = await self.ensure_task("api", parent)
                _, _, summaries = await lock_selected_interfaces(
                    self.session, task=task, interface_ids=selected_ids
                )
            for item in request.changes:
                selection = item.selection
                if selection is not None:
                    self._validate_selection(
                        selection, by_action[item.action_id], summaries[selection.interface_id]
                    )
                chosen["selections"][item.action_id] = (
                    selection.model_dump(mode="json", by_alias=True)
                    if selection is not None
                    else None
                )
            token = coverage_token(frozen, candidate.candidate_id)
            valid_scenarios = {item["scenarioId"] for item in result["scenarios"]}
            review_ids = {review.scenario_id for review in request.repository_reviews}
            if len(review_ids) != len(request.repository_reviews):
                raise match_error("duplicate_repository_review")
            for review in request.repository_reviews:
                if (
                    token is None
                    or review.coverage_token != token
                    or review.scenario_id not in valid_scenarios
                ):
                    raise match_error("invalid_repository_review")
                chosen["repositoryReviews"][review.scenario_id] = (
                    token if review.acknowledged else None
                )
            stale = await self._selection_invalidations(
                parent.project_id, chosen, result, repositories
            )
            eligible = {
                **chosen,
                "selections": {
                    key: value for key, value in chosen["selections"].items() if key not in stale
                },
            }
            run.draft_json = {
                **chosen,
                "updatedBy": self.actor_id,
                "carryActionIds": run.draft_json.get("carryActionIds", {}),
            }
            run.draft_revision += 1
            return self.record_receipt(
                request,
                signature,
                {
                    "draftRevision": run.draft_revision,
                    **chosen,
                    "invalidations": list(stale.values()),
                    "eligibleScenarioIds": eligible_scenarios(result, eligible, token),
                },
            )

    @staticmethod
    def _validate_selection(
        selection: Selection, match: dict[str, Any], actual: dict[str, Any]
    ) -> None:
        if (
            selection.record_version != actual["recordVersion"]
            or selection.definition_digest != actual["definitionDigest"]
        ):
            raise match_error(
                "interface_version_changed", conflict=True, interfaceId=selection.interface_id
            )
        if not actual["generatable"]:
            raise match_error("unsupported_definition")
        ref = {"interfaceId": selection.interface_id, "recordVersion": selection.record_version}
        candidates = [assessment["candidateRef"] for assessment in match["assessments"]]
        if (
            selection.origin == "preselected"
            and match.get("preselectedRef") != ref
            or selection.origin == "candidate"
            and not any(item["interfaceId"] == selection.interface_id for item in candidates)
            or selection.origin == "manual_supplement"
            and any(item["interfaceId"] == selection.interface_id for item in candidates)
        ):
            raise match_error("invalid_selection_origin")

    async def confirm(self, run_id: str, request: ConfirmMatch) -> dict[str, Any]:
        require_match_capability(CONTEXT_VERSION)
        async with self.transaction("review") as parent:
            await self.require_connection(request, parent)
            signature, replay = await self.get_receipt(request, "confirm", run_id)
            if replay is not None:
                return replay
            run, candidate, result, frozen = await self._editable(
                run_id, request.expected_draft_revision
            )
            if candidate.candidate_id != request.candidate_id:
                raise match_error("candidate_changed", conflict=True)
            repositories, status = await recheck_match_inputs(
                self.session,
                requirement_id=self.requirement_id,
                project_id=parent.project_id,
                frozen=frozen,
            )
            chosen = draft(run, result, frozen)
            token = coverage_token(frozen, candidate.candidate_id)
            scenario_ids = set(request.scenario_ids)
            excluded = set(request.acknowledge_excluded_scenario_ids)
            all_scenarios = {item["scenarioId"] for item in result["scenarios"]}
            if (
                len(scenario_ids) != len(request.scenario_ids)
                or len(excluded) != len(request.acknowledge_excluded_scenario_ids)
                or excluded != all_scenarios - scenario_ids
                or not scenario_ids <= set(eligible_scenarios(result, chosen, token))
            ):
                raise match_error("invalid_scenario_scope")
            scenarios = [item for item in result["scenarios"] if item["scenarioId"] in scenario_ids]
            selected = {
                action["actionId"]: Selection.model_validate(
                    chosen["selections"][action["actionId"]]
                )
                for item in scenarios
                for action in item["actions"]
                if chosen["selections"].get(action["actionId"])
            }
            if scenario_ids != set(eligible_scenarios(result, chosen, token, scope=scenario_ids)):
                raise match_error("incomplete_dependency_scope")
            all_dependencies = [
                edge for item in result["scenarios"] for edge in item["dependencies"]
            ]
            dependencies = [edge for edge in all_dependencies if edge["toActionId"] in selected]
            task = await self.ensure_task("api", parent)
            interface_ids = sorted({item.interface_id for item in selected.values()})
            repo_snapshots, definitions, summaries = await lock_selected_interfaces(
                self.session, task=task, interface_ids=interface_ids
            )
            actions = actions_by_id(result)
            scenario_by_action_data = {
                a["actionId"]: row for row in scenarios for a in row["actions"]
            }
            matches = matches_by_action(result)
            evidence = {item["evidenceId"]: item for item in result["evidence"]}
            catalog = (
                await read_catalog(self.session, repositories, status)
                if any(item.origin == "preselected" for item in selected.values())
                else []
            )
            for action_id, selection in selected.items():
                actual = summaries[selection.interface_id]
                self._validate_selection(selection, matches[action_id], actual)
                if (
                    selection.origin != "manual_supplement"
                    and actual["softwareRepositoryId"] not in repositories
                ):
                    raise match_error("source_stale", conflict=True)
                if selection.origin == "preselected" and (
                    preselection(
                        actions[action_id],
                        scenario_by_action_data[action_id],
                        matches[action_id],
                        result["coverageGaps"],
                        evidence,
                        catalog,
                        status,
                    )
                    != {
                        "interfaceId": selection.interface_id,
                        "recordVersion": selection.record_version,
                    }
                ):
                    raise match_error("direct_reference_changed", conflict=True, actionId=action_id)
            confirmation_id = new_id()
            inputs = {
                key: frozen[key]
                for key in ("materialRef", "profileRef", "documentAttachmentIds", "catalogDigest")
            }
            scenario_by_action = {
                a["actionId"]: item["scenarioId"] for item in scenarios for a in item["actions"]
            }
            gaps = [item for item in result["coverageGaps"] if item["scenarioId"] in scenario_ids]
            gaps.extend(
                {
                    "code": {
                        "data": "cross_request_data",
                        "state": "cross_request_state",
                        "sequence": "sequence_not_executed",
                    }[edge["kind"]],
                    "scenarioId": scenario_by_action[edge["toActionId"]],
                    "actionId": edge["toActionId"],
                    "sourceBlockIds": edge["sourceBlockIds"],
                    "detail": "单请求用例无法执行此动作依赖",
                }
                for edge in dependencies
            )
            keys = {}
            for row in definitions:
                identifier = row["interfaceId"]
                interface_key = "if_" + identifier.encode("utf-8").hex()
                row["interfaceKey"] = interface_key
                linked = {
                    aid: item for aid, item in selected.items() if item.interface_id == identifier
                }
                keys[interface_key] = {
                    "interfaceId": identifier,
                    "recordVersion": summaries[identifier]["recordVersion"],
                    "definitionDigest": summaries[identifier]["definitionDigest"],
                    "actionIds": list(linked),
                    "automatic": any(
                        item.origin != "manual_supplement" for item in linked.values()
                    ),
                }
            context = {
                "schemaVersion": CONTEXT_VERSION,
                "confirmationId": confirmation_id,
                "inputRefs": inputs,
                "interfaces": keys,
                "scenarioIds": sorted(scenario_ids),
                "excludedScenarioIds": sorted(excluded),
                "scenarios": scenarios,
                "evidence": result["evidence"],
                "coverageGaps": gaps,
                "dependencies": dependencies,
                "policyVersion": POLICY_VERSION,
                "selections": {
                    aid: item.model_dump(mode="json", by_alias=True)
                    for aid, item in selected.items()
                },
                "repositoryCoverage": frozen["repositories"],
                "repositoryReviews": chosen["repositoryReviews"],
            }
            source = {
                "taskId": task.task_id,
                "taskType": task.task_type,
                "requirementId": self.requirement_id,
                "sourceType": "interface_library",
                "apiWorkflowVersion": "api_three_stage/1.0",
                "softwareRepositories": repo_snapshots,
                "interfaces": definitions,
                "apiMatchContext": context,
                "generationChainManaged": True,
                "requirement": {
                    "requirementId": self.requirement_id,
                    "name": task.name,
                    "instruction": "",
                },
            }
            root = fingerprint_root_input("api_match_confirmation", source)
            context["scopeDigest"] = root.content_hash
            slot = await lock_stage_content(
                self.session, chain_id=candidate.chain_id, stage_id=candidate.stage_id
            )
            if slot is None:
                raise match_error("source_stale", conflict=True)
            match_token = await replace_current_if_unchanged(
                self.session,
                stage_id=candidate.stage_id,
                expected_content_token=slot.content_token,
                candidate_id=candidate.candidate_id,
                expected_candidate_token=candidate.candidate_token,
                actor_id=self.actor_id,
                comment="确认接口匹配范围",
            )
            if match_token is None:
                raise match_error("candidate_changed", conflict=True)
            extraction = await self.queue_attempt(
                task, "api", "interface_extract", request, root, source
            )
            self.session.add(
                ApiInterfaceMatchConfirmation(
                    confirmation_id=confirmation_id,
                    run_id=run.run_id,
                    candidate_id=candidate.candidate_id,
                    confirmed_by=self.actor_id,
                    first_attempt_id=extraction.id,
                    scope_digest=root.content_hash,
                    snapshot_json={"source": source, "inputs": inputs},
                )
            )
            return self.record_receipt(
                request,
                signature,
                {
                    **self._confirmation_receipt_identity(
                        request, run.run_id, candidate.candidate_id
                    ),
                    "confirmationId": confirmation_id,
                    "matchCurrentToken": match_token,
                    "extractionAttemptId": extraction.id,
                    "status": "extract_queued",
                    "replayed": False,
                },
            )

    async def retry_extraction(
        self, confirmation_id: str, request: RetryExtraction
    ) -> dict[str, Any]:
        require_match_capability(CONTEXT_VERSION)
        async with self.transaction("execute") as parent:
            await self.require_connection(request, parent)
            signature, replay = await self.get_receipt(request, "retry-extraction", confirmation_id)
            if replay is not None:
                return replay
            scope = await candidate_stage_scope(
                self.session,
                requirement_id=self.requirement_id,
                kind="api",
                stage="interface_extract",
            )
            if scope is None:
                raise ErrNotFound()
            _, stage_id, task = scope
            root, source = await lock_confirmed_api_source(
                self.session, task=task, confirmation_id=confirmation_id
            )
            confirmation = await find_confirmation(
                self.session, self.requirement_id, confirmation_id
            )
            if confirmation is None:
                raise ErrNotFound()
            attempt = await self.session.scalar(
                select(AiGenerationAttempt)
                .where(
                    AiGenerationAttempt.id == request.failed_attempt_id,
                    AiGenerationAttempt.stage_id == stage_id,
                )
                .with_for_update()
            )
            attempt_source = (
                (attempt.input_snapshot_json or {}).get("source", {}) if attempt else {}
            )
            if (
                attempt is None
                or attempt.status not in {"failed", "canceled", "error"}
                or attempt_source.get("apiMatchContext") != source["apiMatchContext"]
            ):
                raise match_error("extraction_not_failed", conflict=True)
            latest = await self.session.scalar(
                select(AiGenerationAttempt.id)
                .where(
                    AiGenerationAttempt.stage_id == stage_id,
                    AiGenerationAttempt.input_snapshot_json["source"]["apiMatchContext"][
                        "confirmationId"
                    ].as_string()
                    == confirmation_id,
                )
                .order_by(AiGenerationAttempt.attempt_no.desc(), AiGenerationAttempt.id.desc())
                .limit(1)
            )
            if latest != attempt.id:
                raise match_error("extraction_superseded", conflict=True)
            result = await self.queue_attempt(
                task, "api", "interface_extract", request, root, source
            )
            return self.record_receipt(
                request,
                signature,
                {
                    **self._confirmation_receipt_identity(
                        request, confirmation.run_id, confirmation.candidate_id
                    ),
                    "confirmationId": confirmation_id,
                    "extractionAttemptId": result.id,
                    "status": "extract_queued",
                    "replayed": False,
                },
            )
