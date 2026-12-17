"""Requirement generation chain access and candidate-based views."""

from __future__ import annotations

from collections.abc import Callable
from typing import cast

from testing_agent.core.errors import ErrBadRequest, ErrNotFound
from testing_agent.core.sid import new_id
from testing_agent.domain.ai_tasks import task_type_for
from testing_agent.domain.generation_chain import (
    CHAIN_KINDS,
    stage_names,
)
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.requirement import Requirement
from testing_agent.repositories.generation_candidate_view import (
    CandidateStageStatus,
    read_candidate_chain_status,
)
from testing_agent.repositories.generation_chain import GenerationChainRepository
from testing_agent.schemas.generation_chain import (
    GenerationChainOverview,
    GenerationChainView,
)
from testing_agent.schemas.requirement_design import DesignKind
from testing_agent.services.ai_task_scope import GenerationAccess
from testing_agent.services.api_generate_import import ApiCandidateImporter
from testing_agent.services.stage_storage.chain_view import build_chain_view
from testing_agent.services.stored_file import StoredFileService
from testing_agent.services.ui_generation_source import UiGenerationSourceService


class GenerationChainService:
    def __init__(
        self,
        *,
        repository: GenerationChainRepository,
        access: GenerationAccess,
        files: StoredFileService | None,
        api_importer: ApiCandidateImporter,
        ui_sources: UiGenerationSourceService | None = None,
        id_factory: Callable[[], str] = new_id,
    ) -> None:
        self.repository = repository
        self.tasks = access.repository
        self.access = access
        self.files = files
        self.api_importer = api_importer
        self.ui_sources = ui_sources
        self.new_id = id_factory

    async def scope(self, requirement_id: str, user_id: str) -> Requirement:
        return await self.access.ensure_requirement_access(user_id, requirement_id)

    async def _bound_task(self, requirement_id: str, kind: DesignKind) -> AiGenerateTask | None:
        bound_task_id = await self.repository.candidate_chain_task(requirement_id, kind)
        task = await self.tasks.get_task(bound_task_id) if bound_task_id else None
        if bound_task_id and (task is None or task.task_type != task_type_for(kind)):
            raise ErrNotFound()
        if task is not None:
            if task.requirement_id != requirement_id:
                raise ErrNotFound()
            await self.access.validate_task_scope(task)
        return task

    async def candidate_statuses(
        self, requirement_id: str, kind: DesignKind, user_id: str
    ) -> list[CandidateStageStatus]:
        await self.scope(requirement_id, user_id)
        task = await self._bound_task(requirement_id, kind)
        if not task:
            return []
        rows = await read_candidate_chain_status(
            self.tasks.session, requirement_id=requirement_id, kind=kind, task_id=task.task_id
        )
        if rows is None:
            raise ErrBadRequest()
        return rows

    async def overview(self, requirement_id: str, user_id: str) -> GenerationChainOverview:
        """Return every configured chain for the requirement panorama."""
        await self.scope(requirement_id, user_id)
        chains = []
        for item in CHAIN_KINDS:
            kind = cast(DesignKind, item)
            task = await self._bound_task(requirement_id, kind)
            chains.append(await build_chain_view(self.tasks.session, requirement_id, kind, task))
        return GenerationChainOverview(chains=chains)

    async def chain_view(
        self, requirement_id: str, kind: DesignKind, user_id: str
    ) -> GenerationChainView:
        await self.scope(requirement_id, user_id)
        task = await self._bound_task(requirement_id, kind)
        return await build_chain_view(self.tasks.session, requirement_id, kind, task)

    def validate_stage(self, kind: DesignKind, stage: str) -> None:
        if kind not in (*CHAIN_KINDS, "repository_profile") or stage not in stage_names(kind):
            raise ErrBadRequest()
