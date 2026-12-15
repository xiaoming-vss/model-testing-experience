"""Bounded, read-only MySQL diagnostics without SQL text, users or bind values."""

import re
from typing import Any

import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError

from testing_agent.db.health import deadlock_query
from testing_agent.models import Base


def latest_deadlock(status: str, database: str) -> dict[str, Any]:
    _, found, detail = status.partition("LATEST DETECTED DEADLOCK")
    if not found:
        return {"scope": "unavailable"}
    detail = detail.split("\nTRANSACTIONS", 1)[0]
    pairs = set(re.findall(r"of table `([^`]+)`\.`([^`]+)`", detail))
    local = sorted(
        {table for schema, table in pairs if schema == database and table in Base.metadata.tables}
    )
    return {"scope": "current" if local else "other" if pairs else "unknown", "tables": local}


def inspect_load(conn: sa.Connection) -> dict[str, Any]:
    metrics: dict[str, Any] = {}
    metrics["instance"] = {
        name.lower(): int(value)
        for name, value in conn.execute(
            sa.text(
                "SHOW GLOBAL STATUS WHERE Variable_name IN "
                "('Threads_running','Threads_connected','Max_used_connections','Slow_queries',"
                "'Innodb_row_lock_waits','Innodb_row_lock_current_waits','Innodb_row_lock_time')"
            )
        )
    }
    metrics["instance"]["connection_limit"] = conn.scalar(sa.text("SELECT @@max_connections"))
    metrics["instance"]["slow_threshold_seconds"] = float(
        conn.scalar(sa.text("SELECT @@long_query_time"))
    )
    for key, query in (
        ("instance_deadlocks", deadlock_query()),
        ("last_deadlock", sa.text("SHOW ENGINE INNODB STATUS")),
        (
            "statements",
            sa.text(
                "SELECT DIGEST, COUNT_STAR, SUM_ROWS_EXAMINED, SUM_TIMER_WAIT, MAX_TIMER_WAIT "
                "FROM performance_schema.events_statements_summary_by_digest "
                "WHERE SCHEMA_NAME=DATABASE() AND DIGEST IS NOT NULL "
                "ORDER BY SUM_TIMER_WAIT DESC LIMIT 15"
            ),
        ),
    ):
        try:
            rows = conn.execute(query)
            if key == "instance_deadlocks":
                metrics[key] = rows.scalar()
            elif key == "last_deadlock":
                metrics[key] = latest_deadlock(rows.one()[2], conn.engine.url.database or "")
            else:
                metrics[key] = [
                    {
                        "digest": digest,
                        "calls": count,
                        "rows_examined": scanned,
                        "total_ms": round(total / 1e9, 3),
                        "max_ms": round(peak / 1e9, 3),
                    }
                    for digest, count, scanned, total, peak in rows
                ]
        except DBAPIError as error:
            if error.orig is None or error.orig.args[:1] not in (
                (1227,),
                (1142,),
                (1146,),
                (1109,),
            ):
                raise
            metrics[key] = None
    return metrics
