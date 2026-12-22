"""Project-scoped platform generation with durable grant ownership."""

from contextlib import asynccontextmanager

from testing_agent.core.errors import AppError, ErrBadRequest, ErrNotFound, ErrWorkerLeaseLost
from testing_agent.db.savepoint import ensure_outer_transaction
from testing_agent.models.agent import AgentGenerationRun
from testing_agent.repositories.agent_runs import AgentRuns
from testing_agent.repositories.integration_connection import IntegrationConnectionRepository
from testing_agent.schemas.agent_generation import Run
from testing_agent.schemas.generation_candidates import CandidateRunRequest
from testing_agent.schemas.requirement_design import DesignKind
from testing_agent.services.agent_access import AgentAccess, now, project_action
from testing_agent.services.common import list_payload
from testing_agent.services.generation_application_scope import (
    GenerationApplicationScope,
    GenerationParentIdentity,
)
from testing_agent.services.generation_chain import GenerationChainService
from testing_agent.services.generation_dispatch_application import CandidateDispatchApplication
from testing_agent.services.stage_storage.module_progress import module_progress_view
from testing_agent.services.stage_storage.worker import StageWorkerTransitions


class ExternalInputError(AppError):
    """Only fixed rule names and schema paths may be exposed to the client."""


class AgentGenerationAccess:
    def __init__(self, access: AgentAccess, chain: GenerationChainService):
        self.access = access
        self.repo = access.repo
        self.runs = AgentRuns(self.repo.session)
        self.chain = chain

    @asynccontextmanager
    async def authorized(self, header: str, command: str):
        self.access.enabled()
        if command in {"generation.cancel", "review.record"}:
            await self.repo.session.run_sync(ensure_outer_transaction, write=True)
        grant = await self.access.authenticate(header)
        uid, gid = grant.user_id, grant.grant_id
        try:
            yield grant
        except AppError as exc:
            await self.repo.rollback()
            self.repo.event(uid, command, gid, exc.code)
            await self.repo.commit()
            if isinstance(exc, ExternalInputError):
                raise
            if exc.http_code in (403, 404):
                raise ErrNotFound() from exc
            raise AppError(
                exc.code, "平台生成请求未通过，请检查阶段输入和模型连接", exc.http_code
            ) from exc

    async def functional_permissions(
        self, uid: str, gid: str, rid: str, stage: str, *, review: bool, generate: bool = True
    ):
        parent = await GenerationApplicationScope(self.chain, action="execute").authorize(rid, uid)
        await self.access.projects.get_accessible_entity(uid, parent.project_id, action="read")
        required = {"generation:read", "requirement:read", "candidate:read"}
        if review:
            required.add("generation:self-check")
        if generate:
            required.add("generation:external")
        if stage == "detailed_cases":
            required.add("case:read")
        granted = {
            a.operation for a in await self.repo.actions([gid]) if a.project_id == parent.project_id
        }
        if not required <= granted:
            raise ErrNotFound()
        return parent

    async def check(self, gid: str, pid: str, scope: str):
        if not any(
            a.project_id == pid and a.operation == scope for a in await self.repo.actions([gid])
        ):
            raise ErrNotFound()

    def audit(self, grant, command):
        grant.last_used_at = now()
        self.repo.event(grant.user_id, command, grant.grant_id)


class AgentPlatformGeneration(AgentGenerationAccess):
    async def models(self, header: str, pid: str):
        async with self.authorized(header, "generation.models") as grant:
            await self.check(grant.grant_id, pid, "generation:run")
            await self.access.projects.get_accessible_entity(grant.user_id, pid, action="execute")
            rows = await IntegrationConnectionRepository(self.repo.session).list(
                grant.user_id, "llm", pid
            )
            result = list_payload(
                [
                    dict(connectionId=c.connection_id, name=c.name)
                    for c in rows
                    if c.status == "active" and (c.secret_json or {}).get("apiKey")
                ]
            )
            self.audit(grant, "generation.models")
            await self.repo.commit()
            return result

    async def run(self, header: str, rid: str, kind: DesignKind, stage: str, body: Run):
        async with self.authorized(header, "generation.run") as grant:
            uid, gid = grant.user_id, grant.grant_id
            scope = GenerationApplicationScope(self.chain, action="execute")
            parent = await scope.authorize(rid, uid)
            await self.check(gid, parent.project_id, "generation:run")
            if body.source_repository_id and (kind, stage) != ("ui", "ui_surface"):
                raise ErrBadRequest()
            await self.repo.rollback()

            async def recheck(current: GenerationParentIdentity) -> None:
                nonlocal grant
                grant = await self.access.authenticate(header)
                if (grant.user_id, grant.grant_id) != (uid, gid) or current != parent:
                    raise ErrNotFound()
                await self.check(gid, parent.project_id, "generation:run")

            async def bind(attempt_id: str) -> None:
                self.audit(grant, "generation.run")
                self.repo.add(AgentGenerationRun(attempt_id=attempt_id, grant_id=gid))

            receipt = await CandidateDispatchApplication(self.chain).run(
                requirement_id=rid,
                kind=kind,
                stage=stage,
                actor_id=uid,
                before_project_lock=recheck,
                on_queued=bind,
                request=CandidateRunRequest(
                    connection_id=body.connection_id,
                    request_id=body.request_id,
                    source_repository_id=body.source_repository_id,
                ),
            )
            if receipt.replayed:
                await recheck(parent)
                if await scope.authorize(rid, uid) != parent or not await self.runs.owned(
                    gid, uid, receipt.attempt_id
                ):
                    raise ErrNotFound()
                self.audit(grant, "generation.run")
                await self.repo.commit()
            return receipt

    async def progress(self, header: str, attempt_id: str, *, cancel: bool = False):
        command = "generation.cancel" if cancel else "generation.progress"
        operation = "generation:cancel" if cancel else "generation:read"
        async with self.authorized(header, command) as grant:
            row = await self.runs.owned(grant.grant_id, grant.user_id, attempt_id)
            if row is None:
                raise ErrNotFound()
            attempt, stage, pid, chain = row
            await self.check(grant.grant_id, pid, operation)
            scope = GenerationApplicationScope(self.chain, action=project_action(operation))
            parent = await scope.authorize(chain.requirement_id, grant.user_id)
            if parent.project_id != pid:
                raise ErrNotFound()
            if cancel and attempt.status != "canceled":
                worker = await self.runs.lock_worker(attempt)
                if (
                    attempt.status not in {"pending", "claimed", "running"}
                    or not worker
                    or worker.status not in {"pending", "claimed", "running"}
                ):
                    raise ErrWorkerLeaseLost()
                await StageWorkerTransitions(self.repo.session).failed(
                    attempt.stage_id,
                    attempt.id,
                    worker.task_id,
                    error_message="Agent 已取消",
                    status="canceled",
                )
                worker.status = "canceled"
                worker.error_message = "Agent 已取消"
                worker.finished_at = worker.lease_expires_at = now()
            view = module_progress_view(attempt)
            modules = view.modules if view else []
            reason = {
                "failed": "generation_failed",
                "error": "worker_error",
                "canceled": "canceled",
            }.get(attempt.status)
            result = dict(
                attemptId=attempt.id,
                requirementId=chain.requirement_id,
                kind=chain.kind,
                stage=stage,
                status=attempt.status,
                completedModules=sum(m.status == "completed" for m in modules),
                totalModules=len(modules),
                candidateId=await self.runs.candidate(chain.chain_id, attempt)
                if attempt.status == "success"
                else None,
                failureReason=reason,
            )
            self.audit(grant, command)
            await self.repo.commit()
            return result
