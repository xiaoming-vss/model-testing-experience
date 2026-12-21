"""Run independent review calls within the existing task and process budgets."""

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from contextlib import asynccontextmanager

from testing_agent_ai_worker.core.errors import AgentOutputError

from .validation import context


async def review_batches[T](offsets: Iterable[int], run: Callable[[int], Awaitable[T]]) -> list[T]:
    """Preserve input order. On failure wait for sibling sessions to close."""
    async with review_pool() as submit:
        return await asyncio.gather(*(submit(run, offset) for offset in offsets))


@asynccontextmanager
async def review_pool():
    """Allow dependent checks to use free slots without nesting semaphore leases."""
    execution = context.get()
    capacity = max(1, execution.review_concurrency if execution else 4)
    slots = asyncio.Semaphore(capacity)
    limiter = execution.review_limiter if execution else None

    journal = execution.checkpoint if execution else None
    interrupted: AgentOutputError | None = None

    async def limited[T](run: Callable[[int], Awaitable[T]], offset: int) -> T:
        nonlocal interrupted
        async with slots:
            while True:
                if interrupted:
                    raise interrupted
                if not limiter or limiter.acquire(blocking=False):
                    break
                await asyncio.sleep(0.05)
            try:
                return await run(offset)
            except AgentOutputError as error:
                if error.transient and journal:
                    interrupted = error
                raise
            finally:
                if limiter:
                    limiter.release()

    tasks = []

    def submit[T](run: Callable[[int], Awaitable[T]], offset: int) -> asyncio.Task[T]:
        task = asyncio.create_task(limited(run, offset))
        tasks.append(task)
        return task

    try:
        yield submit
    except AgentOutputError as error:
        if error.transient and interrupted:
            # Preserve already-running siblings before restarting. External
            # cancellation still tears down every session in the finally block.
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for result in results:
                if isinstance(result, BaseException) and not (
                    isinstance(result, AgentOutputError) and result.transient
                ):
                    raise result
        raise
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
