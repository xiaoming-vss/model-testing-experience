"""Original-source accounting, causal checks, bounded and cancellable review."""

import asyncio
import unittest
from pathlib import Path
from threading import BoundedSemaphore

from testing_agent_ai_worker.tasks.functional_case_generate.review_batches import review_batches
from testing_agent_ai_worker.tasks.functional_case_generate.step_evidence import (
    missing_triggers,
)
from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
    ValidationContext,
    context,
)
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError


class SourceDepth(unittest.IsolatedAsyncioTestCase):
    def test_missing_trigger_becomes_local_repair(self):
        c = dict(
            case_id="1",
            case_title="取消退款",
            test_steps=["1. 查看结果"],
            sourcePoints=[dict(stage="case_names", pointId="P")],
        )
        inputs = {"cases": [c]}
        self.assertEqual(missing_triggers(inputs, [0])[0]["testPointIds"], ["P"])
        self.assertFalse(missing_triggers(inputs, [1]))
        for invalid in ([], [2]):
            with self.assertRaises(ModelContractError):
                missing_triggers(inputs, invalid)

    async def test_order_limit_and_release_after_exception(self):
        limiter = BoundedSemaphore(2)
        token = context.set(
            ValidationContext(
                Path("."), lambda _: None, review_concurrency=3, review_limiter=limiter
            )
        )
        active = peak = 0

        async def job(i):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            try:
                await asyncio.sleep(0.005 if i % 2 else 0.01)
                if i == 7:
                    raise ValueError
                return i
            finally:
                active -= 1

        try:
            self.assertEqual(await review_batches(range(4), job), list(range(4)))
            self.assertEqual(peak, 2)
            with self.assertRaises(ValueError):
                await review_batches(range(7, 12), job)
            self.assertEqual(active, 0)
            self.assertTrue(limiter.acquire(False))
            self.assertTrue(limiter.acquire(False))
        finally:
            context.reset(token)
