"""Authorized candidate-generation boundary for requirement-linked chains."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from testing_agent.core.errors import ErrBadRequest, dynamic_error
from testing_agent.db.savepoint import ensure_outer_transaction
from testing_agent.domain.api_interface_config import CONFIG_REF
from testing_agent.domain.generation_chain import API_INTERFACE_CONFIG, HISTORICAL_STAGES
from testing_agent.domain.generation_root_fingerprints import IncompleteRootInput
from testing_agent.domain.generation_source_closure import SourceClosureError
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.repositories.auxiliary_execution import lock_or_create_stage
from testing_agent.repositories.generation_candidate_storage import candidate_stage_scope
from testing_agent.repositories.generation_current_chain import ensure_empty_slot
from testing_agent.schemas.generation_candidates import (
    CandidateRunRequest,
    RecordedDispatch,
    UiRecordedRetryRequest,
    UiRecordedRunRequest,
)
from testing_agent.schemas.requirement_design import DesignKind
from testing_agent.services.api_interface_config import ApiInterfaceConfig
from testing_agent.services.api_interface_config_source import (
    configured_source_roots,
    current_interface_configuration,
    lock_configured_definitions,
)
from testing_agent.services.api_interface_match_source import frozen_api_upstream
from testing_agent.services.generation_application_scope import (
    GenerationApplicationScope,
    GenerationParentIdentity,
)
from testing_agent.services.generation_candidate_dispatch import (
    dispatch_candidate_stage,
    replay_candidate_stage,
)
from testing_agent.services.generation_chain import GenerationChainService
from testing_agent.services.generation_document_preparation import (
    PreparedRequirementDocument,
    bind_prepared_document_source,
    lock_prepared_requirement_root,
    prepare_requirement_document,
)
from testing_agent.services.generation_source_errors import (
    closure_error,
    continuation_changed,
    source_error,
)
from testing_agent.services.personal_authorization import require_personal_connection


@dataclass(frozen=True)
class CandidateRunReceipt:
    request_id: str
    attempt_id: str
    replayed: bool


class CandidateDispatchApplication:
    """Prepare trusted inputs and enqueue one candidate with actor authorization.

    This top-level operation owns commit and rollback. It requires a fresh
    request-scoped session without unrelated writes.
    """

    def __init__(self, chain: GenerationChainService) -> None:
        self.chain = chain
        self.session = chain.tasks.session
        self.scope = GenerationApplicationScope(chain, action="execute")

    async def _task(
        self, requirement_id: str, kind: DesignKind, stage: str, *, ensure_stage: bool = False
    ) -> AiGenerateTask:
        scoped = await candidate_stage_scope(
            self.session, requirement_id=requirement_id, kind=kind, stage=stage
        )
        if scoped is None and stage in HISTORICAL_STAGES:
            scoped = await candidate_stage_scope(
                self.session, requirement_id=requirement_id, kind=kind, stage="extracting_text"
            )
            if scoped is not None and ensure_stage:
                chain_id, _, task = scoped
                allocated, _ = await lock_or_create_stage(self.session, task.task_id, stage)
                await ensure_empty_slot(self.session, chain_id=chain_id, stage_id=allocated.id)
        if scoped is None:
            if (kind, stage) == ("api", "interface_extract"):
                raise SourceClosureError("pending_upstream")
            raise dynamic_error(ErrBadRequest, "当前生成链尚未初始化")
        return scoped[2]

    async def _replay(
        self,
        task: AiGenerateTask,
        kind: DesignKind,
        stage: str,
        request: CandidateRunRequest,
        actor_id: str,
    ) -> CandidateRunReceipt | None:
        replay = await replay_candidate_stage(
            self.session, task=task, kind=kind, stage=stage, request=request, actor_id=actor_id
        )
        if replay is None:
            return None
        return CandidateRunReceipt(str(request.request_id), replay.attempt.id, True)

    async def record_ui(
        self,
        requirement_id: str,
        body: UiRecordedRunRequest | UiRecordedRetryRequest,
        actor_id: str,
        candidate_id: str | None = None,
    ) -> CandidateRunReceipt:
        command = RecordedDispatch(
            recorded=body,
            retry_candidate_id=candidate_id,
            request_id=body.request_id,
            connection_id=body.connection_id,
            instruction=body.instruction,
            gitlab_connection_id=body.gitlab_connection_id,
        )
        return await self.run(
            requirement_id=requirement_id,
            kind="ui",
            stage="ui_yaml",
            request=command,
            actor_id=actor_id,
        )

    async def run(
        self,
        *,
        requirement_id: str,
        kind: DesignKind,
        stage: str,
        request: CandidateRunRequest,
        actor_id: str,
        continuation_candidate_id: str | None = None,
        before_project_lock: Callable[[GenerationParentIdentity], Awaitable[None]] | None = None,
        on_queued: Callable[[str], Awaitable[None]] | None = None,
    ) -> CandidateRunReceipt:
        """Dispatch using only locked current roots and explicit candidate selections."""
        try:
            self.chain.validate_stage(kind, stage)
            if request.resume_review_id and (kind, stage) != ("function", "detailed_cases"):
                raise ErrBadRequest()
            retry = request.continuation_retry
            if stage == API_INTERFACE_CONFIG or (
                retry is not None and (kind, stage) != ("api", "interface_extract")
            ):
                raise ErrBadRequest()
            if request.request_id is None:
                request = request.model_copy(update={"request_id": uuid4()})
            if kind == "ui":
                from testing_agent.services.generation_ui_dispatch import UiCandidateDispatch

                attempt_id, replayed = await UiCandidateDispatch(self.chain).run(
                    requirement_id=requirement_id,
                    stage=stage,
                    request=request,
                    actor_id=actor_id,
                    before_project_lock=before_project_lock,
                    on_queued=on_queued,
                )
                return CandidateRunReceipt(str(request.request_id), attempt_id, replayed)
            parent = await self.scope.authorize(requirement_id, actor_id)
            await require_personal_connection(
                self.session, actor_id, "llm", request.connection_id, parent.project_id
            )
            await self.session.rollback()
            if before_project_lock is not None:
                await before_project_lock(parent)
            await self.scope.lock_parents(requirement_id, actor_id, parent)
            task = await self._task(requirement_id, kind, stage)
            await require_personal_connection(
                self.session, actor_id, "llm", request.connection_id, parent.project_id
            )
            replay = await self._replay(task, kind, stage, request, actor_id)
            if replay is not None:
                await self.session.rollback()
                return replay
            await self.session.rollback()
            perf_profile = None
            resolved = []
            if stage == "perf_scenarios" and request.perf_repository_ids:
                from testing_agent.services.repository_profile_current import (
                    RepositoryProfileCurrent,
                )

                if not self.chain.ui_sources:
                    raise ErrBadRequest()
                perf_profile = await RepositoryProfileCurrent(self.chain).read(
                    requirement_id=requirement_id, actor_id=actor_id
                )
                if (
                    not perf_profile
                    or perf_profile.candidate_id != request.source_profile_candidate_id
                ):
                    raise SourceClosureError("concurrent_change")
                resolved = [
                    await self.chain.ui_sources.resolve_current(
                        current=perf_profile,
                        project_id=parent.project_id,
                        user_id=actor_id,
                        repository_id=repository_id,
                        gitlab_connection_id=request.gitlab_connection_id,
                        performance=True,
                    )
                    for repository_id in request.perf_repository_ids
                ]
                await self.session.rollback()
            prepared: PreparedRequirementDocument | None = None
            if kind in {"requirement_analysis", "function", "perf"}:
                if self.chain.files is None:
                    raise dynamic_error(ErrBadRequest, "需求文件存储不可用")
                prepared = await prepare_requirement_document(
                    self.session, requirement_id=requirement_id, files=self.chain.files
                )
                await self.session.rollback()
            if retry is not None or continuation_candidate_id is not None:
                # SQLite ignores FOR UPDATE, so acquire its write lock before observing state.
                await self.session.run_sync(ensure_outer_transaction, write=True)
            if before_project_lock is not None:
                await before_project_lock(parent)
            await self.scope.lock_parents(requirement_id, actor_id, parent)
            task = await self._task(requirement_id, kind, stage, ensure_stage=True)
            await require_personal_connection(
                self.session, actor_id, "llm", request.connection_id, parent.project_id
            )
            replay = await self._replay(task, kind, stage, request, actor_id)
            if replay is not None:
                await self.session.rollback()
                return replay
            source: dict[str, Any] = {
                "taskId": task.task_id,
                "taskType": task.task_type,
                "name": task.name,
                "projectId": task.project_id,
                "sprintId": task.sprint_id,
                "requirementId": requirement_id,
                "sourceContent": "",
                "instruction": request.instruction or "",
                "generationChainManaged": True,
            }
            if kind in {"requirement_analysis", "function", "perf"}:
                assert prepared is not None
                root = await lock_prepared_requirement_root(self.session, prepared=prepared)
                if kind == "requirement_analysis":
                    source.update(
                        {
                            "documentFileId": prepared.document.file_id,
                            "documentHash": prepared.document.sha256,
                            "documentType": prepared.document_type,
                            "documentFilename": prepared.document.filename,
                            "workflowVersion": 2,
                        }
                    )
                    source = bind_prepared_document_source(
                        source=source, prepared=prepared, root=root
                    )
                else:
                    source["sourceType"] = "requirement"
            elif kind == "api":
                if stage != "interface_extract":
                    root, source = await frozen_api_upstream(
                        self.session, task=task, stage=stage, request=request
                    )
                else:
                    configuration = await current_interface_configuration(self.session, task=task)
                    if configuration is None:
                        raise SourceClosureError("pending_upstream")
                    if continuation_candidate_id is not None or retry is not None:
                        guard = request.required_current_source
                        if (
                            guard is None
                            or configuration["contentToken"] != guard.expected_current_token
                            or (
                                continuation_candidate_id is not None
                                and configuration["candidateId"] != continuation_candidate_id
                            )
                        ):
                            raise SourceClosureError("concurrent_change")
                        config = ApiInterfaceConfig(self.chain, requirement_id, actor_id)
                        recovery = await config.continuation(
                            configuration["candidateId"], configuration["contentToken"]
                        )
                        continuation = recovery.continuation
                        latest_attempt_id = continuation.attempt_id if continuation else None
                        if retry is not None:
                            if (
                                continuation is None
                                or latest_attempt_id != retry.expected_attempt_id
                                or continuation.error_code
                                not in {
                                    "continuation_not_queued",
                                    "extraction_failed",
                                    "extraction_canceled",
                                }
                            ):
                                raise continuation_changed(latest_attempt_id)
                        elif latest_attempt_id is not None:
                            # A user may explicitly retry after the adoption commits.
                            await self.session.rollback()
                            return CandidateRunReceipt(
                                str(request.request_id), latest_attempt_id, True
                            )
                    source[CONFIG_REF] = configuration
                    root, repositories, interfaces = await lock_configured_definitions(
                        self.session, task=task, interface_ids=configuration["interfaceIds"]
                    )
                    requirement = await self.chain.tasks.get_requirement(requirement_id)
                    if requirement is None:
                        raise SourceClosureError("source_unknown")
                    source.update(
                        {
                            "sourceType": "interface_library",
                            "interfaces": interfaces,
                            "softwareRepositories": repositories,
                            "apiWorkflowVersion": "api_three_stage/1.0",
                            "requirement": {
                                "requirementId": requirement_id,
                                "name": requirement.name,
                                "instruction": request.instruction or "",
                            },
                        }
                    )
                    source.pop("sourceContent", None)
            else:
                raise SourceClosureError("source_unknown")
            roots = configured_source_roots(task, source, root)
            if kind == "perf":
                if resolved and perf_profile:
                    await RepositoryProfileCurrent(self.chain).lock_verified(
                        requirement_id=requirement_id,
                        document_root=root,
                        source_id=perf_profile.candidate_id,
                        expected=perf_profile,
                    )
                    source.update(
                        bindings=[item.binding for item in resolved],
                        sourceProfileCandidateId=perf_profile.candidate_id,
                        perfPins=[
                            {
                                "softwareRepositoryId": repo["bindingId"],
                                "branch": repo["branch"],
                                "commit": repo["commit"],
                            }
                            for repo in (item.repository for item in resolved)
                        ],
                    )
                from testing_agent.services.perf_generation_sources import prepare_perf_sources

                roots = await prepare_perf_sources(self.session, task, source, root, stage, request)
            result = await dispatch_candidate_stage(
                self.session,
                task=task,
                kind=kind,
                stage=stage,
                request=request,
                actor_id=actor_id,
                source=source,
                current_root_hashes={root.key: root.content_hash for root in roots},
                direct_roots=roots,
            )
            receipt = CandidateRunReceipt(
                str(request.request_id), result.attempt.id, result.replayed
            )
            if on_queued is not None and not result.replayed:
                await on_queued(result.attempt.id)
            await self.session.commit()
            return receipt
        except IncompleteRootInput as exc:
            await self.session.rollback()
            raise source_error("source_unknown") from exc
        except SourceClosureError as exc:
            await self.session.rollback()
            raise closure_error(exc) from exc
        except Exception:
            await self.session.rollback()
            raise
