"""stage-owned worker transitions.

Callers must authorize the actor, lock the WorkerTask first, check worker ID and
lease, validate returned artifacts and commit task plus stage in one transaction.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.errors import ErrBadRequest
from testing_agent.db.savepoint import ensure_outer_transaction
from testing_agent.domain.checkpoint_receipt import CHECKPOINT_RECEIPT_KEY
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.ai_generation_stage import AiGenerationStage
from testing_agent.models.worker_task import WorkerTask
from testing_agent.services.generation_candidate_completion import publish_candidate_attempt
from testing_agent.services.repository_profile_candidates import publish_profile_candidate
from testing_agent.services.stage_storage import DirectStageStorage
from testing_agent.services.stage_storage.module_progress import accept_module_progress
from testing_agent.services.worker_domains.read_access import ensure_read_lease


class StageWorkerTransitions:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.storage = DirectStageStorage(session)

    async def original(
        self, stage_id: str, attempt_id: str
    ) -> tuple[AiGenerationStage, AiGenerationAttempt | None]:
        stage = await self.storage.lock_stage(stage_id)
        attempt = await self.session.scalar(
            select(AiGenerationAttempt)
            .where(AiGenerationAttempt.id == attempt_id, AiGenerationAttempt.stage_id == stage.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return stage, attempt

    async def current(
        self, stage_id: str, attempt_id: str, worker_task_id: str
    ) -> tuple[AiGenerationStage, AiGenerationAttempt]:
        stage, attempt = await self.original(stage_id, attempt_id)
        if (
            attempt is None
            or stage.active_attempt_id != attempt.id
            or attempt.worker_task_id != worker_task_id
            or attempt.status not in {"pending", "claimed", "running"}
        ):
            raise ErrBadRequest()
        return stage, attempt

    async def started(self, stage_id: str, attempt_id: str, worker_task_id: str) -> None:
        _, attempt = await self.current(stage_id, attempt_id, worker_task_id)
        attempt.status = "running"
        attempt.started_at = attempt.started_at or datetime.now(UTC)
        await self.session.flush()

    async def progress(
        self, stage_id: str, attempt_id: str, worker_task_id: str, progress: dict[str, Any]
    ) -> None:
        stage, attempt = await self.current(stage_id, attempt_id, worker_task_id)
        if attempt.status != "running":
            raise ErrBadRequest()
        accept_module_progress(attempt, stage.stage, progress.get("summary"))
        await self.session.flush()

    async def completed(
        self,
        stage_id: str,
        attempt_id: str,
        worker_task_id: str,
        *,
        content: str,
        output_format: str,
        output_context: dict[str, Any] | None,
        checkpoint_task: WorkerTask | None = None,
    ) -> AiGenerationAttempt:
        if output_context is not None and CHECKPOINT_RECEIPT_KEY in output_context:
            raise ErrBadRequest()
        await self.session.run_sync(ensure_outer_transaction)
        async with self.session.begin_nested():
            stage, attempt = await self.current(stage_id, attempt_id, worker_task_id)
            if checkpoint_task is not None:
                ensure_read_lease(checkpoint_task)
            previous = (attempt.output_context_json or {}).get("moduleGeneration")
            if previous is not None:
                output_context = {**(output_context or {}), "moduleGeneration": previous}
            attempt = await self.storage.publish(
                stage_id,
                attempt_id=attempt_id,
                worker_task_id=worker_task_id,
                content=content,
                output_format=output_format,
                output_context=output_context,
            )
            await publish_candidate_attempt(self.session, stage=stage, attempt=attempt)
            await publish_profile_candidate(self.session, stage=stage, attempt=attempt)
            return attempt

    async def failed(
        self,
        stage_id: str,
        attempt_id: str,
        worker_task_id: str,
        *,
        error_message: str,
        status: str = "failed",
    ) -> None:
        if status not in {"failed", "error", "canceled"}:
            raise ErrBadRequest()
        stage, attempt = await self.current(stage_id, attempt_id, worker_task_id)
        attempt.ui_browser_credentials = None
        attempt.status = status
        attempt.error_message = error_message
        attempt.finished_at = datetime.now(UTC)
        stage.active_attempt_id = None
        # A failure never changes an existing approved version. Its error is
        # attached to this attempt for the stage view until the next dispatch.
        await self.session.flush()
