"""Run independent review calls within the existing task and process budgets."""

import asyncio
from collections.abc import Awaitable, Callable, Iterable

from .validation import context


async def review_batches[T](
    offsets: Iterable[int], run: Callable[[int], Awaitable[T]], *, limit: int | None = None
) -> list[T]:
    """Preserve input order. On failure wait for sibling sessions to close."""
    execution = context.get()
    capacity = max(1, execution.review_concurrency if execution else 4)
    if limit is not None:
        if limit < 1:
            raise ValueError("审查并发上限必须为正数")
        capacity = min(capacity, limit)
    slots = asyncio.Semaphore(capacity)
    limiter = execution.review_limiter if execution else None

    async def limited(offset: int) -> T:
        async with slots:
            if limiter:
                while not limiter.acquire(blocking=False):
                    await asyncio.sleep(0.05)
            try:
                return await run(offset)
            finally:
                if limiter:
                    limiter.release()

    tasks = [asyncio.create_task(limited(offset)) for offset in offsets]
    try:
        return await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
