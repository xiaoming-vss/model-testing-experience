"""Operator-only expiry for abandoned, never-claimed live debugging requests."""

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from testing_agent.core.utc import naive_utcnow
from testing_agent.models import ApiCaseRun, UiTestCaseRun, WorkerTask


def retire_debug(session: Session, cutoff: datetime, batch: int, *, apply: bool) -> dict[str, int]:
    """Lock in claim order, recheck eligibility and let the normal terminal sweeper deliver."""
    total: dict[str, int] = {}
    run: Any
    for domain, kind, run in (
        ("api", "api_case_debug", ApiCaseRun),
        ("ui", "case_debug", UiTestCaseRun),
    ):
        eligible = (
            WorkerTask.domain == domain,
            WorkerTask.task_type == kind,
            WorkerTask.status == "pending",
            WorkerTask.created_at < cutoff,
            WorkerTask.worker_id == "",
            WorkerTask.claim_request_id.is_(None),
            WorkerTask.started_at.is_(None),
            WorkerTask.finished_at.is_(None),
            WorkerTask.heartbeat_at.is_(None),
            WorkerTask.lease_expires_at.is_(None),
        )
        live = (
            run.trigger_type == "live_debug",
            run.status == "pending",
            run.started_at.is_(None),
            run.finished_at.is_(None),
            run.created_at < cutoff,
        )
        ids = session.scalars(
            select(WorkerTask.id)
            .join(run, run.run_id == WorkerTask.run_id)
            .where(*eligible, *live)
            .order_by(WorkerTask.id)
            .limit(batch)
        ).all()
        total[domain] = 0 if apply else len(ids)
        if not apply:
            continue
        for key in ids:
            task = session.scalar(
                select(WorkerTask)
                .where(WorkerTask.id == key, *eligible)
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            )
            if task is None:
                continue
            record = session.scalar(
                select(run)
                .where(run.run_id == task.run_id, *live)
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            )
            if record is None:
                continue
            task.status = record.status = "canceled"
            task.finished_at = record.finished_at = naive_utcnow()
            total[domain] += 1
    return total
