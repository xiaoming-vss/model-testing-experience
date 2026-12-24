"""Read-only browser credentials for the currently leased UI surface verification attempt."""

# transaction-bound: the active lease, attempt authority and credential read share one session.

from __future__ import annotations

import json

from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.errors import ErrForbidden, ErrNotFound
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.ai_generation_stage import AiGenerationStage
from testing_agent.models.worker_task import WorkerTask
from testing_agent.services.integration_credentials import IntegrationCredentialCipher
from testing_agent.services.stage_storage.authorization import DirectWorkerAuthority


async def get_ui_surface_browser(
    session: AsyncSession,
    task: WorkerTask,
    authority: DirectWorkerAuthority,
    *,
    cipher: IntegrationCredentialCipher | None,
) -> dict:
    source = authority.input_snapshot.get("source") or {}
    stage = await session.get(AiGenerationStage, authority.stage_id)
    if (
        task.task_type != "ui_case_generate"
        or stage is None
        or not (
            (stage.stage == "ui_surface" and source.get("uiSurfaceMaterial"))
            or (stage.stage == "ui_yaml" and source.get("uiWorkflowVersion") == "ui_recorded/1.0")
        )
    ):
        raise ErrNotFound()
    attempt = await session.get(AiGenerationAttempt, authority.attempt_id)
    if not attempt or not attempt.ui_browser_credentials or cipher is None:
        raise ErrForbidden()
    try:
        return json.loads(cipher.decrypt(attempt.ui_browser_credentials))
    except ValueError:
        raise ErrForbidden() from None
