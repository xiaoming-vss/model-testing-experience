"""Bounded Prometheus range-vector reads. Never accept a URL or expression from a report request."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from testing_agent.core.config import Settings
from testing_agent.core.errors import AppError
from testing_agent.domain.perf_report import DURATIONS, Row, describe
from testing_agent.models.perf_run import PerfRun
from testing_agent.services.perf_run import PerfRunService

NAMES = {
    "vus",
    "http_reqs_total",
    "mtx_step_failures_total",
    *(f"mtx_{kind}_request_duration_{stat}" for kind in ("case", "step") for stat in DURATIONS),
}
LIVE_NAMES = {
    "http_reqs_total",
    "iterations_total",
    *(f"mtx_case_request_duration_{stat}" for stat in DURATIONS),
}
MAX_BYTES = 16 * 1024 * 1024
MAX_SAMPLES = 250_000


class ReportError(Exception):
    """Only stable reason codes may leave this module."""


@dataclass(frozen=True)
class Source:
    url: str
    run_id: str
    project_id: str
    steps: dict[tuple[str, str], str]
    headers: dict[str, str] = field(repr=False)


async def source_for(service: PerfRunService, run: PerfRun, settings: Settings) -> Source:
    connection = await service.monitoring.get_connection(run.monitoring_connection_id)
    snapshot = run.monitoring_snapshot_json or {}
    if not (
        connection
        and connection.enabled
        and connection.project_id == run.project_id
        and connection.connection_id == snapshot.get("connectionId")
        and connection.remote_write_url == snapshot.get("remoteWriteUrl")
    ):
        raise ReportError("connection_changed")
    url = connection.remote_write_url
    parsed = urlsplit(url)
    if (
        url not in settings.perf_report_urls
        or not url.endswith("/api/v1/write")
        or parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.fragment
        or parsed.query
    ):
        raise ReportError("unsupported_connection")
    try:
        auth = service.monitoring_service.remote_write_auth(connection)
    except AppError as exc:
        raise ReportError("query_denied") from exc
    headers = {}
    if auth["type"] == "basic":
        import base64

        credentials = base64.b64encode(
            (auth["username"] + ":" + auth["password"]).encode()
        ).decode()
        headers["Authorization"] = "Basic " + credentials
    elif auth["type"] == "bearer":
        headers["Authorization"] = "Bearer " + auth["token"]
    elif auth["type"] == "headers":
        for name, value in auth["headers"].items():
            if name.lower() not in {"authorization", "x-scope-orgid", "x-api-key", "x-tenant-id"}:
                raise ReportError("unsupported_connection")
            headers[name] = value
    return Source(
        url.removesuffix("write") + "query",
        run.run_id,
        run.project_id,
        {(s.scenario, s.name): s.step_id for s in describe(run, None).steps},
        headers,
    )


async def read_samples(source: Source, start: int, end: int, *, latest: bool = False) -> list[Row]:
    seconds = math.ceil((end - start) / 1000) + 1
    query = (
        '{__name__=~"k6_('
        + "|".join(sorted(LIVE_NAMES if latest else NAMES))
        + ')",project_id='
        + json.dumps(source.project_id)
        + ",run_id="
        + json.dumps(source.run_id)
        + "}["
        + str(seconds)
        + "s]"
    )
    if latest:
        query = "last_over_time(" + query + ")"
    content = bytearray()
    try:
        async with httpx.AsyncClient(timeout=4, trust_env=False, follow_redirects=False) as client:
            async with client.stream(
                "POST",
                source.url,
                headers=source.headers,
                data={"query": query, "time": str(end / 1000), "timeout": "3s"},
            ) as response:
                if response.status_code in (401, 403):
                    raise ReportError("query_denied")
                response.raise_for_status()
                async for chunk in response.aiter_bytes(65536):
                    content.extend(chunk)
                    if len(content) > MAX_BYTES:
                        raise ReportError("too_many_samples")
        payload = json.loads(content)
        if payload["status"] != "success" or payload.get("warnings"):
            raise ReportError("incomplete_response")
        records = payload["data"]["result"]
        if latest:
            for record in records:
                record["values"] = [record["value"]]
        return extract(source, records, start, end)
    except (httpx.HTTPError, ValueError, TypeError, KeyError, OverflowError, AttributeError) as exc:
        raise ReportError("query_failed") from exc


def extract(source: Source, records: list[Row], start: int, end: int) -> list[Row]:
    rows = []
    count = 0
    for record in records:
        labels = record["metric"]
        metric = labels["__name__"].removeprefix("k6_")
        if (
            metric not in NAMES
            and metric not in LIVE_NAMES
            or labels.get("project_id") != source.project_id
            or labels.get("run_id") != source.run_id
        ):
            continue
        scenario = labels.get("scenario", "")
        step = source.steps.get((scenario, labels.get("step", "")), "")
        if metric.startswith("mtx_step_") and not step:
            continue
        points = []
        for stamp, raw in record["values"]:
            t = round(float(stamp) * 1000)
            v = float(raw)
            if start <= t <= end and math.isfinite(v):
                points.append((t, v))
        count += len(points)
        if count > MAX_SAMPLES:
            raise ReportError("too_many_samples")
        if points:
            rows.append(
                {
                    "id": hashlib.sha256(json.dumps(labels, sort_keys=True).encode()).hexdigest(),
                    "metric": metric,
                    "scenario": scenario if scenario in {k[0] for k in source.steps} else "",
                    "step": step,
                    "expected": labels.get("expected_response") in {"true", "false"},
                    "failed": labels.get("expected_response") == "false",
                    "points": points,
                }
            )
    return rows
