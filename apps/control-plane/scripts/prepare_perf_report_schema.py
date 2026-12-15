"""Check or add only the report queue on a local, already stamped MySQL baseline."""

import argparse
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from sqlalchemy.engine import make_url

from testing_agent.core.config import load_settings
from testing_agent.models.perf_report import PerfReport


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    settings = load_settings(args.config)
    url = make_url(settings.database_url)
    if (
        settings.env != "local"
        or url.host not in ("127.0.0.1", "localhost")
        or url.get_backend_name() != "mysql"
    ):
        parser.error("Requires a local MySQL development database")
    engine = sa.create_engine(url.set(drivername="mysql+pymysql"))
    table = PerfReport.metadata.tables[PerfReport.__tablename__]
    with engine.begin() as connection:
        if MigrationContext.configure(connection).get_current_heads() != ("20261103_0001",):
            raise ValueError("Expected the current pre-release baseline")
        inspector = sa.inspect(connection)
        if not inspector.has_table("perf_runs"):
            raise ValueError("Missing perf_runs")
        if not inspector.has_table(table.name):
            if not args.apply:
                print("Missing perf_run_reports")
                return 1
            table.create(connection)
        inspector = sa.inspect(connection)
        columns = {c["name"] for c in inspector.get_columns(table.name)}
        if columns != set(table.columns.keys()) or not any(
            i["column_names"] == ["status", "due_at"] for i in inspector.get_indexes(table.name)
        ):
            raise ValueError("Unexpected report table structure")
    print("perf_run_reports is ready")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
