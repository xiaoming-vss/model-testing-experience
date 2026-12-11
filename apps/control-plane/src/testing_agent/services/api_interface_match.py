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
    MATCH_TYPE,
    action_alignment,
    digest,
    direct_matches,
    preselection,
    truncated_action_status,
)
from testing_agent.domain.generation_chain import initial_stage_names
from testing_agent.domain.generation_root_fingerprints import (
    IncompleteRootInput,
)
from testing_agent.domain.generation_source_closure import RootSnapshot, SourceClosureError
from testing_agent.domain.project_policy import ProjectAction
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.api_interface_match import (
    ApiInterfaceMatchReceipt,
    ApiInterfaceMatchRun,
)
from testing_agent.models.software_repository import SoftwareRepository
from testing_agent.repositories.api_interface_match import (
    find_confirmation,
    find_run,
    read_direct_references,
    read_extraction_attempt,
    read_interface_summaries,
    read_match_recovery_status,
    run_output,
)
from testing_agent.repositories.auxiliary_execution import lock_or_create_stage
from testing_agent.repositories.generation_candidate_storage import (
    candidate_stage_scope,
)
from testing_agent.repositories.generation_current_chain import (
    bind_current_chain,
    ensure_empty_slot,
)
from testing_agent.schemas.api_interface_match import (
    MatchCommand,
    RetryExtraction,
    StartMatch,
)
from testing_agent.schemas.generation_candidates import CandidateRunRequest
from testing_agent.schemas.requirement_design import DesignKind
from testing_agent.services.api_interface_match_gate import require_match_capability
from testing_agent.services.api_interface_match_source import (
    MatchInputError,
    lock_confirmed_api_source,
    recheck_match_inputs,
)
from testing_agent.services.generation_application_scope import (
    GenerationApplicationScope,
    GenerationParentIdentity,
)
from testing_agent.services.generation_candidate_dispatch import dispatch_candidate_stage
from testing_agent.services.generation_chain import GenerationChainService
from testing_agent.services.personal_authorization import require_personal_connection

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
        if operation == "retry-extraction" and "runId" not in response:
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

    async def retry_extraction(
        self, confirmation_id: str, request: RetryExtraction
    ) -> dict[str, Any]:
        async with self.transaction("execute") as parent:
            await self.require_connection(request, parent)
            signature, replay = await self.get_receipt(request, "retry-extraction", confirmation_id)
            if replay is not None:
                return replay
            require_match_capability(CONTEXT_VERSION)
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
