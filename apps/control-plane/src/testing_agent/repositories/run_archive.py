"""Cold run details. The caller owns one transaction per bounded batch."""

import hashlib
import json
import zlib
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified, set_committed_value

from testing_agent.core.enums import PERF_RUN_TERMINAL_STATUSES, RUN_TERMINAL_STATUSES
from testing_agent.models import (
    ApiCaseRun,
    IntegrationJob,
    PerfReport,
    PerfRun,
    UiTestCaseRun,
    UiTestSuiteRun,
    UiTestSuiteRunItem,
    WorkerNode,
    WorkerTask,
)
from testing_agent.models.run_archive import ApiDetail, PerfDetail, SuiteDetail, UiDetail
from testing_agent.repositories.runtime import ACTIVE

DETAILS: dict[Any, tuple[Any, dict[str, Any]]] = {
    ApiCaseRun: (ApiDetail, {"response_snapshot_json": None}),
    UiTestCaseRun: (UiDetail, {"step_results_json": None}),
    UiTestSuiteRunItem: (SuiteDetail, {"step_results_json": None}),
    PerfRun: (PerfDetail, {"summary_json": None, "log_tail": ""}),
}
LIMIT = 64 * 1024 * 1024


def unpack(detail: Any, fields: dict[str, Any]) -> dict[str, Any]:
    if not detail or not 0 < detail.original_size <= LIMIT:
        raise ValueError("Missing or invalid archive")
    decoder = zlib.decompressobj()
    raw = decoder.decompress(detail.payload, detail.original_size + 1)
    if (
        not decoder.eof
        or decoder.unused_data
        or len(raw) != detail.original_size
        or hashlib.sha256(raw).hexdigest() != detail.sha256
    ):
        raise ValueError("Archive checksum mismatch")
    data = json.loads(raw)
    if not isinstance(data, dict) or data.keys() != fields.keys():
        raise ValueError("Invalid archive fields")
    return data


async def hydrate(session: AsyncSession, rows: Iterable[Any]) -> None:
    pending = {row.id: row for row in rows if getattr(row, "details_archived", False)}
    if not pending:
        return
    archive, fields = DETAILS[type(next(iter(pending.values())))]
    ids = list(pending)
    for i in range(0, len(ids), 500):
        batch = ids[i : i + 500]
        records = await session.scalars(select(archive).where(archive.owner_id.in_(batch)))
        found = {record.owner_id: record for record in records}
        for key in batch:
            for name, value in unpack(found.get(key), fields).items():
                set_committed_value(pending[key], name, value)


def candidates(model: Any, cutoff: datetime, restore: bool) -> Any:
    stmt = select(model).where(model.details_archived.is_(restore)).order_by(model.id)
    if restore:
        return stmt
    states = PERF_RUN_TERMINAL_STATUSES if model is PerfRun else RUN_TERMINAL_STATUSES
    stmt = stmt.where(model.finished_at < cutoff, model.status.in_(states))
    if model is UiTestSuiteRunItem:
        stmt = stmt.where(
            exists().where(
                UiTestSuiteRun.suite_run_id == model.suite_run_id,
                UiTestSuiteRun.status.in_(states),
                UiTestSuiteRun.finished_at < cutoff,
                UiTestSuiteRun.trigger_type != "live_debug",
            )
        )
    else:
        stmt = stmt.where(model.trigger_type != "live_debug")
    if model is PerfRun:
        stmt = stmt.where(
            ~exists().where(
                PerfReport.run_id == model.run_id,
                PerfReport.status.in_(("pending", "building", "running")),
            )
        )
    return stmt


def move_history(
    session: Session, cutoff: datetime, batch: int, *, apply: bool, restore: bool = False
) -> dict[str, int]:
    counts = {}
    for model, (archive, fields) in DETAILS.items():
        stmt = candidates(model, cutoff, restore).limit(batch)
        # Discover without range locks, then lock and recheck only selected primary keys.
        ids = session.scalars(stmt.with_only_columns(model.id)).all()
        counts[model.__tablename__] = len(ids)
        if not apply or not ids:
            continue
        rows = session.scalars(
            stmt.where(model.id.in_(ids))
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        ).all()
        counts[model.__tablename__] = len(rows)
        for row in rows:
            if restore:
                detail = session.get(archive, row.id)
                data = unpack(detail, fields)
                if any(getattr(row, name) != empty for name, empty in fields.items()):
                    raise ValueError("Restore would overwrite newer details")
                session.delete(detail)
            else:
                raw = json.dumps(
                    {name: getattr(row, name) for name in fields},
                    ensure_ascii=False,
                    allow_nan=False,
                ).encode()
                detail = archive(
                    owner_id=row.id,
                    payload=zlib.compress(raw),
                    sha256=hashlib.sha256(raw).hexdigest(),
                    original_size=len(raw),
                )
                unpack(detail, fields)
                session.add(detail)
                data = fields
            for name, value in data.items():
                setattr(row, name, value)
            row.details_archived = not restore
            if hasattr(row, "updated_at"):
                # Keep the business timestamp unchanged during storage maintenance.
                flag_modified(row, "updated_at")
    return counts


def prune_nodes(session: Session, cutoff: datetime, batch: int, *, apply: bool) -> int:
    node = WorkerNode
    protected = (*ACTIVE, "unknown", "pending", "queued", "quarantined")
    stmt = (
        select(node)
        .where(
            node.last_seen_at < cutoff,
            node.draining.is_(False),
            func.json_length(node.labels) == 0,
            ~exists().where(
                WorkerTask.worker_id == node.worker_id,
                WorkerTask.domain == node.domain,
                WorkerTask.status.in_(protected),
            ),
            ~exists().where(
                IntegrationJob.worker_id == node.worker_id,
                node.domain == "integration",
                IntegrationJob.status.in_(protected),
            ),
        )
        .order_by(node.last_seen_at)
        .limit(batch)
    )
    if apply:
        stmt = stmt.with_for_update(skip_locked=True)
    count = 0
    for row in session.scalars(stmt):
        if row.labels:
            continue
        if apply:
            session.delete(row)
        count += 1
        if count >= batch:
            break
    return count
