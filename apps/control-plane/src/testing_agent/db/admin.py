"""Operator-only MySQL administration. No maintenance writes without --apply."""

import argparse
import json
import zlib
from datetime import timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session

from testing_agent.core.config import load_settings
from testing_agent.core.utc import naive_utcnow
from testing_agent.db.diagnostics import inspect_load
from testing_agent.db.governance import describe, indexes, integrity, plan, sync
from testing_agent.repositories.debug_backlog import retire_debug
from testing_agent.repositories.run_archive import move_history, prune_nodes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in (
        "check",
        "diff",
        "plan",
        "indexes",
        "diagnose",
        "integrity",
        "verify-restore",
        "sync",
        "archive",
        "restore-history",
        "prune-nodes",
        "retire-debug",
    ):
        cmd = sub.add_parser(name)
        if name in ("archive", "restore-history", "prune-nodes", "retire-debug", "sync"):
            cmd.add_argument("--apply", action="store_true")
        if name in ("archive", "restore-history", "prune-nodes", "retire-debug"):
            cmd.add_argument("--batch", type=int, default=100)
        if name in ("archive", "prune-nodes", "retire-debug"):
            cmd.add_argument(
                "--days",
                type=int,
                default={"prune-nodes": 30, "retire-debug": 7, "archive": 90}[name],
            )
    args = parser.parse_args()
    days = getattr(args, "days", 90)
    if hasattr(args, "batch") and not (1 <= args.batch <= 500 and 1 <= days <= 36500):
        parser.error("Invalid batch or retention")
    name = args.action
    if name == "indexes":
        print(json.dumps(indexes(), indent=2))
        return 0
    url = sa.make_url(load_settings().database_url)
    if url.get_backend_name() != "mysql" or not url.database:
        parser.error("Configure an explicit MySQL database")
    url = url.set(drivername="mysql+pymysql")
    engine = sa.create_engine(url, hide_parameters=True)
    try:
        with engine.begin() as conn:
            if name == "diagnose":
                print(json.dumps(inspect_load(conn)))
                return 0
            changes = [] if name == "sync" and args.apply else plan(conn)
            report = {
                "action": name,
                "changes": describe(changes),
                "apply": getattr(args, "apply", False),
            }
            if name in ("integrity", "verify-restore"):
                report["violations"] = integrity(conn)
            elif name == "sync" and args.apply:
                report["applied"] = sync(conn)
            elif hasattr(args, "batch"):
                if changes:
                    raise ValueError("Run db check before maintenance")
                cutoff = naive_utcnow() - timedelta(days=days)
                with Session(conn) as session, session.begin():
                    if name == "retire-debug":
                        report["canceled" if args.apply else "eligible"] = retire_debug(
                            session, cutoff, args.batch, apply=args.apply
                        )
                    elif name == "prune-nodes":
                        report["nodes"] = prune_nodes(session, cutoff, args.batch, apply=args.apply)
                    else:
                        report["rows"] = move_history(
                            session,
                            cutoff,
                            args.batch,
                            apply=args.apply,
                            restore=name == "restore-history",
                        )
        print(json.dumps(report, ensure_ascii=False))
        return int(
            bool(report.get("violations") or (changes and name in ("check", "verify-restore")))
        )
    except (ValueError, sa.exc.SQLAlchemyError, zlib.error) as exc:
        print(
            json.dumps(
                {
                    "action": name,
                    "error": type(exc).__name__,
                    "message": "Inspect db plan and db integrity before retrying",
                }
            )
        )
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
