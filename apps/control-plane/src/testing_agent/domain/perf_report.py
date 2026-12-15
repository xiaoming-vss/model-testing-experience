"""Common calculations for online Prometheus data and immutable report shards."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import datetime
from typing import Any

from testing_agent.core.utc import as_utc
from testing_agent.models.perf_report import PerfReport
from testing_agent.models.perf_run import PerfRun
from testing_agent.schemas.perf_report import Criterion, Metrics, Report, ReportStep, Trend

Row = dict[str, Any]
DURATIONS = {"avg": "avg", "p95": "p(95)", "p99": "p(99)"}
REASONS = ("request", "check", "extract")


def execution_bounds(run: PerfRun) -> tuple[datetime | None, datetime | None]:
    """MySQL DATETIME without fsp can round off the last k6 flush."""
    result = run.result_json or {}

    def precise(key: str, fallback: datetime | None) -> datetime | None:
        raw = result.get(key)
        if isinstance(raw, str) and raw:
            try:
                return as_utc(datetime.fromisoformat(raw))
            except ValueError:
                pass
        return as_utc(fallback)

    return precise("startedAt", run.started_at), precise("finishedAt", run.finished_at)


def describe(run: PerfRun, archive: PerfReport | None) -> Report:
    case = (run.spec_json or {}).get("case", {})
    metrics = (run.summary_json or {}).get("metrics", {})
    steps: list[ReportStep] = []
    for chain in case.get("chains") or [case]:
        for step in chain.get("steps", []):
            key = f"s{len(steps) + 1}"
            selector = "{report_step:" + key + "}"

            def values(metric: str, suffix: str = selector) -> Row:
                return metrics.get(metric + suffix, {}).get("values", {})

            req = values("http_reqs")
            duration = values("http_req_duration")
            stats = {
                "requests": req.get("count"),
                "qps": req.get("rate"),
                "failureRate": values("http_req_failed").get("rate"),
                **{k: duration.get(v) for k, v in DURATIONS.items()},
                **{
                    r: values(
                        "mtx_step_failures", "{report_step:" + key + ",reason:" + r + "}"
                    ).get("count")
                    for r in REASONS
                },
            }
            path = step.get("path", "").split("?")[0].split("#")[0]
            steps.append(
                ReportStep(
                    step_id=key,
                    scenario=chain.get("scenarioId", "main"),
                    name=step["name"],
                    method=step.get("method", "GET"),
                    path_template=path if path.startswith("/") else "",
                    values=stats,
                )
            )
    acceptance = case.get("acceptance") or {}
    confirmed = acceptance.get("source") == "user_confirmed" and acceptance.get("confirmed") is True
    criteria = []
    # Failed preflight runs can retain a snapshot rejected by the Worker.
    raw_criteria = acceptance.get("criteria")
    for metric, expressions in (raw_criteria if isinstance(raw_criteria, dict) else {}).items():
        if not isinstance(expressions, list):
            continue
        result = metrics.get(metric, {})
        for expr in expressions:
            if not isinstance(expr, str):
                continue
            ok = result.get("thresholds", {}).get(expr, {}).get("ok")
            valid = (
                confirmed
                and run.status == "completed"
                and bool(result.get("values"))
                and "summary_missing" not in (run.flags_json or [])
            )
            stat = re.split(r"[<>=!]", expr, maxsplit=1)[0].strip()
            actual = (result.get("values") or {}).get(stat)
            criteria.append(
                Criterion(
                    metric=metric,
                    expression=expr,
                    passed=ok if valid else None,
                    actual=actual if isinstance(actual, (int, float)) else None,
                )
            )
    start, end = execution_bounds(run)
    return Report(
        run_id=run.run_id,
        started_at=start,
        finished_at=end,
        archive_status=archive.status if archive else "unavailable",
        archive_error=archive.error_code if archive else "",
        steps=steps,
        criteria=criteria,
        confirmed=confirmed,
        load=case.get("load", {}).get("model", ""),
    )


def combine(rows: list[Row]) -> list[Row]:
    """Join overlapping shards by original series identity and source timestamp."""
    merged: dict[str, Row] = {}
    for row in rows:
        entry = merged.setdefault(row["id"], {**row, "points": {}})
        entry["points"].update(row["points"])
    return [{**row, "points": sorted(row["points"].items())} for row in merged.values()]


def counter_windows(
    rows: list[Row], start: int, end: int, width: int, window: int, complete_start: bool
) -> tuple[dict[int, float], ...]:
    """Merge independent counter increments before computing the window ratio.

    A sparse failure series may only appear once. Its first observation counts
    when we have the complete run, but never infer a rate from one HTTP sample.
    """
    increments: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    observed: set[int] = set()
    business_observed = False
    for row in rows:
        is_http = row["metric"] == "http_reqs_total"
        if not is_http and row["metric"] != "mtx_step_failures_total":
            continue
        previous = None
        for ts, value in row["points"]:
            stamp = start + round((ts - start) / width) * width
            if stamp > end:
                stamp -= width
            delta = value if previous is None or value < previous else value - previous
            if is_http:
                observed.add(stamp)
            else:
                business_observed = True
            if previous is not None or ts >= start and complete_start:
                counts = increments[stamp]
                if is_http:
                    counts[0] += delta
                    if row["failed"]:
                        counts[1] += delta
                else:
                    counts[2] += delta
            previous = value
    rates: dict[int, float] = {}
    errors: dict[int, float] = {}
    ratios: dict[int, float] = {}
    business: dict[int, float] = {}
    ordered = sorted(observed)
    left = 0
    for idx, stamp in enumerate(ordered):
        if stamp < start or not idx:
            continue
        while left < idx and ordered[left] < stamp - window:
            left += 1
        if left == idx:
            continue
        elapsed = (stamp - ordered[left]) / 1000
        if elapsed < 0.5:
            continue
        values = [increments[t] for t in ordered[left + 1 : idx + 1]]
        volume = sum(v[0] for v in values)
        rates[stamp] = volume / elapsed
        errors[stamp] = sum(v[1] for v in values)
        if volume:
            ratios[stamp] = errors[stamp] * 100 / volume
        if business_observed:
            business[stamp] = (
                sum(
                    increments.get(t, (0, 0, 0))[2]
                    for t in range(ordered[left] + width, stamp + 1, width)
                )
                / elapsed
            )
    return rates, errors, ratios, business


def calculate(
    result: Metrics,
    rows: list[Row],
    selected: list[str],
    max_points: int,
    *,
    complete_start: bool = True,
) -> Metrics:
    start, end = result.start, result.to
    width = max(1000, math.ceil((end - start) / ((max_points - 1) * 1000)) * 1000)
    result.resolution_sec = width // 1000
    rows = combine(rows)

    def bucket(stamp: int) -> int:
        return start + min((end - start) // width, round((stamp - start) / width)) * width

    def series(
        metric: str, unit: str, values: dict[int, float], key: str = "", scenario: str = ""
    ) -> None:
        if not values:
            return
        points: list[tuple[int, float | None]] = []
        for stamp, value in sorted(values.items()):
            if points and stamp - points[-1][0] > max(width * 2, 3000):
                points.append((points[-1][0] + width, None))
            points.append((stamp, value))
        result.series.append(
            Trend(metric=metric, unit=unit, step_id=key, scenario=scenario, points=points)
        )

    http = [r for r in rows if r["metric"] == "http_reqs_total"]

    def total(row: Row) -> float:
        values = [v for _, v in row["points"]]
        return values[-1] + sum(a for a, b in zip(values, values[1:], strict=False) if b < a)

    for name, items in (("requests", http), ("failed", [r for r in http if r["failed"]])):
        if http and (name == "requests" or all(r["expected"] for r in http)):
            result.totals[name] = sum(total(r) for r in items)
    window = max(5000, width)
    for key in ["", *selected]:
        scoped = [r for r in rows if not key or r["step"] == key]
        rates, failures, ratios, business = counter_windows(
            scoped, start, end, width, window, complete_start
        )
        series("qps", "req/s", rates, key)
        if all(r["expected"] for r in scoped if r["metric"] == "http_reqs_total"):
            series("failed", "次", failures, key)
            series("failureRate", "%", ratios, key)
        series("stepFailures", "次/s", business, key)
        prefix = "mtx_step_request_duration_" if key else "mtx_case_request_duration_"
        for r in scoped:
            metric = r["metric"]
            if metric == "vus" and not key:
                series("vus", "VU", {bucket(t): v for t, v in r["points"] if start <= t <= end})
            if metric.startswith(prefix):
                series(
                    metric.removeprefix(prefix),
                    "ms",
                    {bucket(t): v * 1000 for t, v in r["points"] if start <= t <= end},
                    key,
                    r["scenario"],
                )
    if not result.series or not any(s.metric == "qps" for s in result.series):
        result.warnings.append("insufficient_samples")
    result.quality = "partial" if result.warnings else "ready"
    return result
