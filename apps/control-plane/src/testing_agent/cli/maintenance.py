"""Local scheduled InnoDB/S3 snapshot, isolated recovery and bounded history rotation."""

import argparse
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import time
from contextlib import ExitStack
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.orm import Session

from testing_agent.core.config import Settings, load_settings
from testing_agent.core.object_storage import ObjectStorage
from testing_agent.core.utc import naive_utcnow
from testing_agent.db.governance import BASELINE_LOCK, integrity, plan
from testing_agent.repositories.run_archive import move_history
from testing_agent.services.storage_backup import checksum, create_backup, restore_backup

DOCKER = ["docker", "--host", "unix:///var/run/docker.sock"]


def docker(*args: str, **env: str) -> str:
    return subprocess.run(
        [*DOCKER, *args],
        env={**os.environ, **env},
        capture_output=True,
        check=True,
        text=True,
        timeout=90,
    ).stdout.strip()


def container(stack: ExitStack, image: str, port: int, **env: str) -> int:
    name = "mtx-rehearsal-" + uuid4().hex
    flags = [part for key in env for part in ("--env", key)]
    cid = docker(
        "run",
        "--rm",
        "--detach",
        "--pull=never",
        "--name",
        name,
        "--publish",
        f"127.0.0.1::{port}",
        *flags,
        image,
        **env,
    )
    stack.callback(docker, "rm", "--force", cid)
    return int(docker("port", cid, f"{port}/tcp").split(":")[-1])


def rehearse(settings: Settings, folder: Path) -> dict[str, int]:
    """Always construct a fresh target. Never accept a restore DSN or bucket from the caller."""
    with ExitStack() as stack:
        password = secrets.token_hex(32)
        database = "mtx_drill_" + uuid4().hex
        port = container(
            stack, "mysql:8.4", 3306, MYSQL_ROOT_PASSWORD=password, MYSQL_DATABASE=database
        )
        access, secret = secrets.token_hex(9), secrets.token_hex(24)
        sport = container(
            stack, "rustfs/rustfs:1.0.3", 9000, RUSTFS_ACCESS_KEY=access, RUSTFS_SECRET_KEY=secret
        )
        url = sa.URL.create(
            "mysql+pymysql",
            username="root",
            password=password,
            host="127.0.0.1",
            port=port,
            database=database,
        )
        target = replace(
            settings,
            database_url=url.render_as_string(hide_password=False),
            s3=replace(
                settings.s3,
                endpoint=f"http://127.0.0.1:{sport}",
                bucket="drill-" + uuid4().hex,
                access_key=access,
                secret_key=secret,
                addressing_style="path",
            ),
            integration_worker_key=secrets.token_hex(32),
            integration_execution=replace(
                settings.integration_execution,
                enabled=False,
                claim_enabled=False,
                accept_submissions=False,
                runtime_generation=uuid4().hex,
            ),
        )
        probe = sa.create_engine(url, connect_args={"connect_timeout": 2}, hide_parameters=True)
        stack.callback(probe.dispose)
        for _ in range(90):
            try:
                with probe.connect() as conn:
                    if conn.scalar(sa.text("SELECT DATABASE()")) == database:
                        break
            except sa.exc.OperationalError:
                pass
            time.sleep(1)
        else:
            raise TimeoutError("Isolated MySQL startup failed")
        ObjectStorage(target.s3).client.create_bucket(Bucket=target.s3.bucket)
        return restore_backup(target, folder)


def rotate(settings: Settings, root: Path, days: int, batch: int) -> dict:
    url = sa.make_url(settings.database_url)
    if url.get_backend_name() != "mysql" or not url.database or not settings.s3.enabled:
        raise ValueError("Require configured MySQL and S3")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.stat().st_mode & 0o077:
        raise ValueError("Private backup directory required")
    if shutil.disk_usage(root).free < 5 * 1024**3:
        raise ValueError("Insufficient free space")
    engine = sa.create_engine(url.set(drivername="mysql+pymysql"), hide_parameters=True)
    try:
        with engine.connect() as conn:
            if conn.scalar(sa.select(sa.func.get_lock(BASELINE_LOCK, 0))) != 1:
                raise ValueError("Database maintenance already active")
            try:
                if plan(conn):
                    raise ValueError("Schema drift")
                conn.commit()
                with tempfile.TemporaryDirectory(dir=root, prefix=".incomplete-") as tmp:
                    folder = Path(tmp) / "snapshot"
                    source = create_backup(settings, folder, online=True)
                    restored = rehearse(settings, folder)
                    if source != restored:
                        raise ValueError("Restored inventory mismatch")
                    name = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
                    result = {
                        "snapshot": name,
                        **source,
                        "manifest": checksum(folder / "manifest.json"),
                    }
                    (folder / "verified.json").write_text(json.dumps(result))
                    folder.rename(root / name)
                if days:
                    with conn.begin():
                        if plan(conn) or integrity(conn):
                            raise ValueError("Source drift or integrity failure")
                        with Session(conn) as session, session.begin():
                            result["archived"] = move_history(
                                session, naive_utcnow() - timedelta(days=days), batch, apply=True
                            )
                        if integrity(conn):
                            raise ValueError("Archive verification failed")
                return result
            finally:
                conn.scalar(sa.select(sa.func.release_lock(BASELINE_LOCK)))
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--archive-days", type=int, default=0)
    parser.add_argument("--batch", type=int, default=50)
    args = parser.parse_args()
    if not 0 <= args.archive_days <= 36500 or not 1 <= args.batch <= 500:
        parser.error("Invalid retention or batch")
    try:
        print(json.dumps(rotate(load_settings(), args.directory, args.archive_days, args.batch)))
    except Exception as exc:
        print(json.dumps({"maintenance": "failed", "error": type(exc).__name__}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
