from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from testing_agent.core.config import Settings
from testing_agent.core.errors import AppError
from testing_agent.core.http_diagnostics import safe_exception_trace
from testing_agent.core.utc import as_utc
from testing_agent.domain.perf_report import Row, calculate, describe
from testing_agent.models.perf_report import PerfReport
from testing_agent.schemas.perf_report import Metrics, Report
from testing_agent.services.perf_archive import read_archive
from testing_agent.services.perf_prometheus import ReportError, read_samples, source_for
from testing_agent.services.perf_run import PerfRunService

logger = logging.getLogger(__name__)


async def report(service: PerfRunService, user_id: str, run_id: str, settings: Settings) -> Report:
    run = await service.report_run(user_id, run_id)
    archive = await service.repository.session.get(PerfReport, run_id)
    info = describe(run, archive)
    if info.started_at and not info.finished_at and run.status in ("running", "stopping"):
        now = datetime.now(UTC)
        info.as_of = now
        try:
            source = await source_for(service, run, settings)
            await service.repository.session.commit()
            async with asyncio.timeout(5):
                rows = await read_samples(source, millis(info.started_at), millis(now), latest=True)
            http = [r for r in rows if r["metric"] == "http_reqs_total"]
            iterations = [r for r in rows if r["metric"] == "iterations_total"]
            if iterations:
                info.live["iterations"] = sum(r["points"][-1][1] for r in iterations)
            if http:
                info.live["requests"] = sum(r["points"][-1][1] for r in http)
                elapsed = (now - info.started_at).total_seconds()
                if elapsed > 0:
                    info.live["qps"] = info.live["requests"] / elapsed
                if all(r["expected"] for r in http):
                    info.live["failed"] = sum(r["points"][-1][1] for r in http if r["failed"])
                for k in ("avg", "p95", "p99"):
                    trends = [r for r in rows if r["metric"] == "mtx_case_request_duration_" + k]
                    if len(trends) == 1 and len({s.scenario for s in info.steps}) == 1:
                        info.live[k] = trends[0]["points"][-1][1] * 1000
        except (TimeoutError, ReportError) as exc:
            info.live_error = str(exc) if isinstance(exc, ReportError) else "query_timeout"
    return info


def millis(dt: datetime) -> int:
    return int(as_utc(dt).timestamp() * 1000)


async def metrics(
    service: PerfRunService,
    settings: Settings,
    user_id: str,
    run_id: str,
    start: datetime | None,
    end: datetime | None,
    steps: list[str],
    limit: int,
) -> Metrics:
    run = await service.report_run(user_id, run_id)
    session = service.repository.session
    archive = await session.get(PerfReport, run_id)
    info = describe(run, archive)
    if len(steps) > 8 or not set(steps).issubset({s.step_id for s in info.steps}):
        raise AppError(422, "接口不属于本次运行或选择超过 8 个", 422)
    if not info.started_at:
        return Metrics(run_id=run_id, start=0, to=0)
    first = millis(info.started_at)
    last = millis(info.finished_at or datetime.now(UTC))
    left = max(first, millis(start)) if start else first
    right = min(last, millis(end)) if end else last
    if left > right or start and end and start >= end:
        raise AppError(422, "请选择运行范围内的有效时间段", 422)
    result = Metrics(run_id=run_id, start=left, to=right)
    since = max(first, left - max(5000, (right - left) // (limit - 1) + 1000))
    rows: list[Row] = []
    if archive and archive.manifest and settings.s3.enabled:
        manifest = archive.manifest
        if archive.status == "partial":
            result.warnings.append("incomplete_coverage")
        await session.commit()
        try:
            rows = await asyncio.to_thread(read_archive, settings.s3, manifest, since, right)
            result.source = "archive"
        except Exception as exc:
            logger.warning("Archive read failed run_id=%s %s", run_id, safe_exception_trace(exc))
            result.warnings.append("archive_read_failed")
    if result.source == "none":
        try:
            source = await source_for(service, run, settings)
            await session.commit()
            async with asyncio.timeout(5):
                rows = await read_samples(source, since, right)
            result.source = "prometheus"
        except (TimeoutError, ReportError) as exc:
            result.warnings.append(str(exc) if isinstance(exc, ReportError) else "query_timeout")
            result.quality = "unavailable"
            return result
    if not rows:
        result.quality = "unavailable" if info.finished_at else "pending"
        result.warnings.append("no_samples")
        return result
    calculate(result, rows, list(dict.fromkeys(steps)), limit, complete_start=since == first)
    if left != first or right != last:
        result.totals.clear()
    return result
