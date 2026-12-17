from sqlalchemy import inspect, select

from testing_agent.core.errors import ErrNotFound
from testing_agent.models.agent import AgentCandidateCheck
from testing_agent.models.generation_candidates import AiGenerationCandidate
from testing_agent.repositories.base import BaseRepository


class AgentReviews(BaseRepository):
    async def installed(self) -> bool:
        return await self.session.run_sync(
            lambda s: inspect(s.connection()).has_table(AgentCandidateCheck.__tablename__)
        )

    async def candidate(self, chain_id: str, stage_id: str, candidate_id: str, snapshot_id: str):
        candidate = await self.session.scalar(
            select(AiGenerationCandidate)
            .where(
                AiGenerationCandidate.chain_id == chain_id,
                AiGenerationCandidate.stage_id == stage_id,
                AiGenerationCandidate.candidate_id == candidate_id,
                AiGenerationCandidate.snapshot_id == snapshot_id,
                AiGenerationCandidate.disposition == "available",
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if candidate is None:
            raise ErrNotFound()
        return candidate

    async def check(self, candidate: AiGenerationCandidate, *, lock: bool = False):
        query = select(AgentCandidateCheck).where(
            AgentCandidateCheck.snapshot_id == candidate.snapshot_id,
            AgentCandidateCheck.candidate_id == candidate.candidate_id,
        )
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return await self.session.scalar(query)
