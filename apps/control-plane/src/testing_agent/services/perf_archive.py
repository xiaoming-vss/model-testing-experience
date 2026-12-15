"""Durable report queue. Storage I/O runs outside the claim and publication transactions."""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import logging
from datetime import timedelta

# transaction-bound: claim and fenced publication use separate sessions around external I/O.
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from testing_agent.core.config import Settings
from testing_agent.core.http_diagnostics import safe_exception_trace
from testing_agent.core.object_storage import ObjectStorage, ObjectStorageSettings
from testing_agent.core.utc import naive_utcnow
from testing_agent.domain.perf_report import Row, execution_bounds
from testing_agent.models.perf_run import PerfRun
from testing_agent.repositories.perf_report import claim, owned
from testing_agent.services.perf_prometheus import MAX_BYTES, ReportError, Source, read_samples

logger = logging.getLogger(__name__)
SHARD_MS = 900_000


def put(storage: ObjectStorage, key: str, rows: list[Row]) -> str:
    raw = json.dumps(rows, separators=(",", ":"), allow_nan=False).encode()
    if len(raw) > MAX_BYTES:
        raise ReportError("too_many_samples")
    body = gzip.compress(raw)
    digest = hashlib.sha256(body).hexdigest()
    storage.client.put_object(
        Bucket=storage.settings.bucket,
        Key=key,
        Body=body,
        ContentType="application/gzip",
        Metadata={"sha256": digest},
    )
    head = storage.client.head_object(Bucket=storage.settings.bucket, Key=key)
    if head["ContentLength"] != len(body) or head["Metadata"].get("sha256") != digest:
        raise ReportError("archive_corrupt")
    return digest


def read_archive(
    settings: ObjectStorageSettings, manifest: list[Row], start: int, end: int
) -> list[Row]:
    storage = ObjectStorage(settings)
    rows = []
    size = 0
    for part in manifest:
        if part["end"] < start or part["start"] > end:
            continue
        stream = storage.client.get_object(Bucket=settings.bucket, Key=part["key"])["Body"]
        try:
            body = stream.read(MAX_BYTES + 1)
        finally:
            stream.close()
        if hashlib.sha256(body).hexdigest() != part["sha256"]:
            raise ReportError("archive_corrupt")
        raw = gzip.decompress(body)
        size += len(raw)
        if size > MAX_BYTES * 3:
            raise ReportError("too_many_samples")
        for row in json.loads(raw):
            row["points"] = [p for p in row["points"] if start <= p[0] <= end]
            if row["points"]:
                rows.append(row)
    return rows


async def save_parts(
    storage: ObjectStorage, run: PerfRun, source: Source, prefix: str, manifest: list[Row]
) -> bool:
    first, last = execution_bounds(run)
    if not first or not last:
        raise ReportError("no_execution")
    start = int(first.timestamp() * 1000)
    end = int(last.timestamp() * 1000)
    expected = (
        (run.summary_json or {})
        .get("metrics", {})
        .get("http_reqs", {})
        .get("values", {})
        .get("count")
    )
    latest = {}
    empty = False
    for left in range(start, end + 1, SHARD_MS):
        right = min(left + SHARD_MS - 1, end)
        rows = await read_samples(source, left, right)
        if not rows:
            empty = True
            continue
        for row in rows:
            if row["metric"] == "http_reqs_total":
                latest[row["id"]] = row["points"][-1][1]
        key = f"{prefix}{left}.json.gz"
        digest = await asyncio.to_thread(put, storage, key, rows)
        manifest.append({"key": key, "start": left, "end": right, "sha256": digest, "version": 1})
    if not manifest:
        raise ReportError("no_samples")
    return (
        not empty
        and bool(latest)
        and sum(latest.values()) == expected
        and "remote_write_error" not in (run.flags_json or [])
    )


def clean(storage: ObjectStorage, prefix: str, keep: set[str]) -> None:
    bucket = storage.settings.bucket
    for page in storage.client.get_paginator("list_objects_v2").paginate(
        Bucket=bucket, Prefix=prefix
    ):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if key not in keep:
                storage.client.delete_object(Bucket=bucket, Key=key)


async def archive_once(sessions: async_sessionmaker[AsyncSession], settings: Settings) -> bool:
    from testing_agent.api.deps_perf import get_perf_run_service
    from testing_agent.services.perf_prometheus import source_for

    async with sessions() as session:
        entry = await claim(session)
        if not entry:
            return False
        task, run = entry
        run_id, attempt = task.run_id, task.generation
        await session.commit()
    prefix = f"{settings.s3.prefix.strip('/')}/perf-reports/v1/{run_id}/"
    manifest: list[Row] = []
    error = ""
    try:
        storage = await asyncio.to_thread(ObjectStorage, settings.s3)
        if run is None:
            await asyncio.to_thread(clean, storage, prefix, set())
        else:
            async with sessions() as session:
                source = await source_for(get_perf_run_service(session, settings), run, settings)
            async with asyncio.timeout(480):
                complete = await save_parts(storage, run, source, f"{prefix}{attempt}/", manifest)
            if not complete:
                error = "incomplete_coverage"
            if attempt > 1 and (complete or attempt >= 4):
                # Only older generations are retired. A newer claim may already be writing.
                for prior in range(1, attempt):
                    await asyncio.to_thread(clean, storage, f"{prefix}{prior}/", set())
    except ReportError as exc:
        error = str(exc)
        manifest = []
    except Exception as exc:
        logger.error("Report storage failure run_id=%s %s", run_id, safe_exception_trace(exc))
        error = "storage_error"
        manifest = []
    async with sessions() as session:
        current = await owned(session, run_id, attempt)
        if current is None:
            return True
        current.error_code = error
        if run is None:
            if not error:
                await session.delete(current)
            else:
                current.due_at = naive_utcnow() + timedelta(hours=1)
        elif error and attempt <= 3:
            current.status = "pending"
            current.due_at = naive_utcnow() + timedelta(seconds=(5, 15, 60)[attempt - 1])
        else:
            current.status = ("partial" if error else "ready") if manifest else "failed"
            current.manifest = manifest
        await session.commit()
    return True


async def monitor_reports(sessions: async_sessionmaker[AsyncSession], settings: Settings) -> None:
    while True:
        try:
            if await archive_once(sessions, settings):
                continue
        except Exception as exc:
            logger.error("Report archive sweep failed %s", safe_exception_trace(exc))
        await asyncio.sleep(5)
