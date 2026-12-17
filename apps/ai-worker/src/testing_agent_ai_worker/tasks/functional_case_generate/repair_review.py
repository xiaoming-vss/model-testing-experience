"""Bounded recovery for review sessions, never for a business verdict."""

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from testing_agent_ai_worker.core.errors import AgentOutputError

Judge = Callable[[str, int], Awaitable[Any]]
LOGGER = logging.getLogger("testing_agent_ai_worker")


def recover_review(judge: Judge) -> Judge:
    """Resend only the interrupted request, without replaying accepted changes."""

    async def request(prompt: str, phase: int) -> Any:
        try:
            return await judge(prompt, phase)
        except (TimeoutError, ConnectionError, AgentOutputError) as error:
            if isinstance(error, AgentOutputError) and error.reason != "empty_final_response":
                raise
            LOGGER.info("repair_review_retry phase=%s reason=%s", phase, type(error).__name__)
        return await judge(prompt, phase)

    return request
