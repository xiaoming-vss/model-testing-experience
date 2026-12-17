"""Project-scoped generation reads, independent of workflow mutation services."""

from dataclasses import dataclass

from testing_agent.core.errors import ErrNotFound
from testing_agent.domain.generation_chain import optional_upstream_stages
from testing_agent.repositories.generation_candidate_storage import current_source_candidate_id
from testing_agent.schemas.agent_generation import Basis, Detail, Graph, Stage, Status, Summary
from testing_agent.schemas.generation_chain import ChainStageView, GenerationChainView
from testing_agent.schemas.requirement_design import DesignKind
from testing_agent.services.generation_candidate_queries import CandidateQueries, basis_sources
from testing_agent.services.generation_chain import GenerationChainService


def project_stage(chain: GenerationChainView, stage: ChainStageView) -> Stage:
    return Stage(
        kind=chain.kind,
        stage=stage.stage,
        label=stage.label,
        state=stage.state,
        configured=chain.configured,
        required_stages=stage.upstream_stages,
        optional_stages=list(optional_upstream_stages(chain.kind, stage.stage)),
        continuation_stage=stage.continuation_stage,
        active_run_id=stage.active_run_id or None,
    )


@dataclass(frozen=True)
class AgentGeneration:
    chain: GenerationChainService
    requirement_id: str

    async def graph(self, uid: str) -> Graph:
        view = await self.chain.overview(self.requirement_id, uid)
        return Graph(
            requirement_id=self.requirement_id,
            stages=[project_stage(chain, stage) for chain in view.chains for stage in chain.stages],
        )

    async def status(self, uid: str, kind: DesignKind, stage: str) -> Status:
        queries = CandidateQueries(self.chain)
        scope = await queries.scope(self.requirement_id, kind, stage, uid)
        chain = await self.chain.chain_view(self.requirement_id, kind, uid)
        for row in chain.stages:
            if row.stage == stage:
                current = (
                    await current_source_candidate_id(
                        queries.session, chain_id=scope[0], stage_id=scope[1]
                    )
                    if scope
                    else None
                )
                return Status(
                    requirement_id=self.requirement_id,
                    current_candidate_id=current,
                    **project_stage(chain, row).model_dump(),
                )
        raise ErrNotFound()

    async def candidates(self, uid: str, kind: DesignKind, stage: str, page: int, size: int):
        result = await CandidateQueries(self.chain).list(
            self.requirement_id, kind, stage, uid, page, size
        )
        return {
            "total": result.total,
            "items": [Summary.model_validate(row, from_attributes=True) for row in result.items],
        }

    async def detail(self, uid: str, kind: DesignKind, stage: str, candidate: str) -> Detail:
        row, is_current = await CandidateQueries(self.chain).load_candidate(
            self.requirement_id, kind, stage, candidate, uid
        )
        return Detail.model_validate(
            dict(
                requirement_id=self.requirement_id,
                kind=kind,
                stage=stage,
                candidate_id=row.candidate_id,
                snapshot_id=row.snapshot_id,
                generation_mode=row.generation_mode,
                disposition=row.disposition,
                is_current=is_current,
                created_at=row.created_at,
                format=row.format,
                content=row.content,
                basis_sources=[
                    Basis.model_validate(item, from_attributes=True)
                    for item in basis_sources(row.source_manifest_json)
                ],
            )
        )
