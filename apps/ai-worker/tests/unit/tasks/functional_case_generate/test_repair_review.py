import asyncio
import unittest
from unittest.mock import AsyncMock

from testing_agent_ai_worker.core.errors import AgentOutputError
from testing_agent_ai_worker.tasks.functional_case_generate.repair_review import recover_review


class ReviewRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_transient_failure_has_only_one_retry(self):
        for error in (
            TimeoutError(),
            ConnectionError(),
            AgentOutputError("empty", reason="empty_final_response"),
        ):
            bot = AsyncMock(side_effect=[error, error, "unused"])
            with self.assertRaises(type(error)):
                await recover_review(bot)("request", 2)
            self.assertEqual(bot.await_count, 2)

    async def test_cancellation_and_unclassified_errors_are_never_retried(self):
        for error in (
            asyncio.CancelledError(),
            AgentOutputError("stop", reason="cancelled"),
            AgentOutputError("auth", reason="error"),
        ):
            bot = AsyncMock(side_effect=[error, "unused"])
            with self.assertRaises(type(error)):
                await recover_review(bot)("request", 2)
            self.assertEqual(bot.await_count, 1)
