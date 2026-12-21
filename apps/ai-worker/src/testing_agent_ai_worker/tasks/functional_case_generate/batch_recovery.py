"""Bounded subdivision inside a single dispatch slot. Never replay a rejected response."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from .validation import BatchBudget, OutputTruncated, UnassignedTargets, batch_budget, context

LOGGER = logging.getLogger("testing_agent_ai_worker")
MAX_DEPTH = 4


async def run_partitioned[T, R](
    batch: T,
    *,
    stage: str,
    identity: object,
    run: Callable[[T, str], Awaitable[R]],
    divide: Callable[[T], tuple[T, T] | None],
) -> list[R]:
    """Remember split decisions separately from validated child results for same-attempt restart."""
    execution = context.get()
    journal = execution.checkpoint if execution else None
    root = journal.reserve(["split-v1", stage, identity, batch]) if journal else ""

    async def visit(part: T, path: str) -> list[R]:
        key = f"{root}-split-{path}"
        if (
            len(path) < MAX_DEPTH
            and journal
            and (
                (key in journal.previous and await asyncio.to_thread(journal.read, key) == "split")
                or (journal.preparing_generation and journal.fallback.get(key) == "split")
            )
        ):
            journal.remember(key, "split")
            children = divide(part)
        else:
            children = None
        if not children:
            try:
                return [await run(part, path)]
            except (OutputTruncated, UnassignedTargets) as exc:
                children = divide(part) if len(path) < MAX_DEPTH else None
                if not children:
                    raise
                LOGGER.info(
                    "functional_batch_split task_id=%s run_id=%s stage=%s depth=%d reason=%s",
                    execution.task_id if execution else "",
                    execution.run_id if execution else "",
                    stage,
                    len(path) + 1,
                    type(exc).__name__,
                )
                if journal:
                    await asyncio.to_thread(journal.write, key, "split")
                    journal.remember(key, "split")
        left, right = children
        return await visit(left, path + "0") + await visit(right, path + "1")

    budget = (
        execution.budgets.setdefault(root, BatchBudget()) if execution and root else BatchBudget()
    )
    token = batch_budget.set(budget)
    try:
        return await visit(batch, "")
    finally:
        batch_budget.reset(token)


def halves[T](items: list[T]) -> tuple[list[T], list[T]] | None:
    """Keep a single item intact even if it exceeds the model limit."""
    middle = len(items) // 2
    if middle:
        return items[:middle], items[middle:]
    return None
