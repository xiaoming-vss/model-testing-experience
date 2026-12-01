"""Read-only browser credentials for the currently leased UI surface verification attempt."""

# transaction-bound: the active lease, attempt authority and credential read share one session.

from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.errors import ErrForbidden, ErrNotFound
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.ai_generation_stage import AiGenerationStage
from testing_agent.services.integration_credentials import IntegrationCredentialCipher
from testing_agent.services.stage_storage.worker_service import DirectStageWorkerService
from testing_agent.services.worker import find_task


async def get_ui_surface_browser(
    session: AsyncSession,
    task_id: str,
    *,
    cipher: IntegrationCredentialCipher | None,
) -> dict:
    task = await find_task(session, "ai", task_id)
    expires = task.lease_expires_at
    if not expires or expires.replace(tzinfo=expires.tzinfo or UTC) <= datetime.now(UTC):
        raise ErrForbidden()
    authority = await DirectStageWorkerService(session).authorize(task)
    source = authority.input_snapshot.get("source") or {}
    stage = await session.get(AiGenerationStage, authority.stage_id)
    if (
        task.task_type != "ui_case_generate"
        or stage is None
        or stage.stage != "ui_surface"
        or not source.get("uiSurfaceMaterial")
    ):
        raise ErrNotFound()
    attempt = await session.get(AiGenerationAttempt, authority.attempt_id)
    if not attempt or not attempt.ui_browser_credentials or cipher is None:
        raise ErrForbidden()
    try:
        return json.loads(cipher.decrypt(attempt.ui_browser_credentials))
    except ValueError:
        raise ErrForbidden() from None
