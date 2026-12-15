"""Bounded per-engine statistics. Never capture statements, parameters or URLs."""

from collections import deque
from threading import Lock
from time import perf_counter
from typing import Any
from weakref import WeakKeyDictionary

from opentelemetry import metrics, trace
from sqlalchemy import Engine, event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession


class Samples:
    def __init__(self) -> None:
        self.lock = Lock()
        self.times: deque[float] = deque(maxlen=2048)
        self.errors = self.slow = self.total = 0

    def record(self, elapsed: float, error: bool) -> None:
        with self.lock:
            self.times.append(elapsed)
            self.total += 1
            self.slow += int(elapsed >= 500)
            self.errors += int(error)

    def read(self) -> dict[str, Any]:
        with self.lock:
            times = sorted(self.times)
            return dict(
                total=self.total,
                slow=self.slow,
                errors=self.errors,
                samples=len(times),
                p95=round(times[(95 * len(times) - 1) // 100], 2) if times else 0,
                p99=round(times[(99 * len(times) - 1) // 100], 2) if times else 0,
            )


engines: WeakKeyDictionary[Engine, Samples] = WeakKeyDictionary()
duration = metrics.get_meter(__name__).create_histogram("db.client.operation.duration", unit="s")
tracer = trace.get_tracer(__name__)


def observe(engine: Engine) -> None:
    if engine in engines:
        return
    stats = engines[engine] = Samples()

    @event.listens_for(engine, "before_cursor_execute")
    def start(conn, cursor, statement, parameters, context, many):
        operation = getattr(getattr(context.compiled, "statement", None), "__visit_name__", None)
        context.db_operation = (
            operation if operation in ("select", "insert", "update", "delete") else "other"
        )
        context.db_started = perf_counter()
        context.db_span = tracer.start_span(
            "db." + context.db_operation, kind=trace.SpanKind.CLIENT
        )

    def finish(context: Any, error: bool) -> None:
        if not getattr(context, "db_started", None):
            return
        elapsed = perf_counter() - context.db_started
        context.db_started = None
        stats.record(elapsed * 1000, error)
        attributes = {
            "db.operation.name": context.db_operation,
            "db.slow": elapsed >= 0.5,
            "db.failed": error,
        }
        duration.record(elapsed, attributes)
        context.db_span.set_attributes(attributes)
        context.db_span.end()

    @event.listens_for(engine, "after_cursor_execute")
    def end(conn, cursor, statement, parameters, context, many):
        finish(context, False)

    @event.listens_for(engine, "handle_error")
    def failed(error):
        finish(error.execution_context, True)


def deadlock_query():
    # MySQL 8.4 exposes this counter separately from global row-lock status.
    return text(
        "SELECT COUNT FROM information_schema.INNODB_METRICS "
        "WHERE NAME='lock_deadlocks' AND STATUS='enabled'"
    )


async def _deadlocks(session: AsyncSession) -> int | None:
    try:
        value = await session.scalar(deadlock_query())
    except DBAPIError as error:
        # Keep the panel available without PROCESS or access to the metrics table.
        if error.orig is None or error.orig.args[:1] not in ((1227,), (1142,), (1109,), (1146,)):
            raise
        return None
    return None if value is None else int(value)


async def health(session: AsyncSession) -> dict[str, Any]:
    engine = session.get_bind().engine
    pool = engine.pool
    stats = engines.get(engine, Samples()).read()
    for key in ("size", "checkedout", "overflow"):
        fn = getattr(pool, key, None)
        stats[key] = max(0, fn()) if callable(fn) else None
    stats.update(locks={}, tables=[])
    if engine.dialect.name == "mysql":
        rows = await session.execute(
            text(
                "SHOW GLOBAL STATUS WHERE Variable_name IN ("
                "'Innodb_row_lock_waits','Innodb_row_lock_current_waits',"
                "'Innodb_row_lock_time')"
            )
        )
        stats["locks"] = {name.lower(): int(value) for name, value in rows}
        deadlocks = await _deadlocks(session)
        if deadlocks is not None:
            stats["locks"]["innodb_deadlocks"] = deadlocks
        tables = await session.execute(
            text(
                "SELECT TABLE_NAME, COALESCE(TABLE_ROWS,0), "
                "COALESCE(DATA_LENGTH,0)+COALESCE(INDEX_LENGTH,0) AS bytes_used "
                "FROM information_schema.tables WHERE TABLE_SCHEMA=DATABASE() "
                "ORDER BY bytes_used DESC, TABLE_NAME LIMIT 10"
            )
        )
        stats["tables"] = [
            dict(name=name, rows=int(count), bytes=int(size)) for name, count, size in tables
        ]
    return stats
