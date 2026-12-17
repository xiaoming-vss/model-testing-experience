from sqlalchemy import select

from testing_agent.models.agent import AgentGenerationRun
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.ai_generation_stage import AiGenerationStage
from testing_agent.models.generation_candidates import (
    AiGenerationCandidate,
    RequirementGenerationChain,
)
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.base import BaseRepository


class AgentRuns(BaseRepository):
    async def owned(self, gid: str, uid: str, attempt_id: str):
        query = (
            select(
                AiGenerationAttempt,
                AiGenerationStage.stage,
                AiGenerateTask.project_id,
                RequirementGenerationChain,
            )
            .select_from(AgentGenerationRun)
            .join(AiGenerationAttempt, AiGenerationAttempt.id == AgentGenerationRun.attempt_id)
            .join(AiGenerationStage, AiGenerationStage.id == AiGenerationAttempt.stage_id)
            .join(AiGenerateTask, AiGenerateTask.task_id == AiGenerationStage.task_id)
            .join(
                RequirementGenerationChain,
                RequirementGenerationChain.task_id == AiGenerateTask.task_id,
            )
            .where(
                AgentGenerationRun.grant_id == gid,
                AgentGenerationRun.attempt_id == attempt_id,
                AiGenerationAttempt.requested_by == uid,
                AiGenerationAttempt.operation == "generate",
                RequirementGenerationChain.requirement_id == AiGenerateTask.requirement_id,
            )
        )
        return (await self.session.execute(query)).one_or_none()

    async def lock_worker(self, attempt: AiGenerationAttempt):
        return await self.session.scalar(
            select(WorkerTask)
            .where(
                WorkerTask.domain == "ai",
                WorkerTask.task_id == attempt.worker_task_id,
                WorkerTask.run_id == attempt.id,
            )
            .with_for_update()
        )

    async def candidate(self, chain_id: str, attempt: AiGenerationAttempt):
        return await self.session.scalar(
            select(AiGenerationCandidate.candidate_id).where(
                AiGenerationCandidate.chain_id == chain_id,
                AiGenerationCandidate.stage_id == attempt.stage_id,
                AiGenerationCandidate.origin_attempt_id == attempt.id,
                AiGenerationCandidate.current_attempt_id == attempt.id,
            )
        )

    async def submitted(self, attempt_id: str):
        return await self.session.get(AiGenerationAttempt, attempt_id, with_for_update=True)
