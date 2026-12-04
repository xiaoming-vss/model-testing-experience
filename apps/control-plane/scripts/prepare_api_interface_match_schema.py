"""Check or add the API matching objects on an already stamped MySQL baseline."""

import argparse
from pathlib import Path

import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Connection

from testing_agent.core.config import load_settings
from testing_agent.models import Base

TABLES = {
    "api_interface_match_runs",
    "api_interface_match_confirmations",
    "api_interface_match_receipts",
}
CAPABILITY = "required_capability"
INDEX = "idx_api_match_requirement_created"


def _worker_column(connection: Connection) -> dict | None:
    return next(
        (
            column
            for column in sa.inspect(connection).get_columns("worker_tasks")
            if column["name"] == CAPABILITY
        ),
        None,
    )


def prepare(connection: Connection, *, apply: bool = False) -> bool:
    """Add only missing objects. A dry run returns whether the schema is ready."""
    if connection.dialect.name != "mysql":
        raise ValueError("Only an existing MySQL baseline is supported")
    project = Path(__file__).resolve().parents[1]
    config = Config(str(project / "alembic.ini"))
    config.set_main_option("script_location", str(project / "alembic"))
    baseline = ScriptDirectory.from_config(config).get_revision("20261103_0001")
    assert baseline is not None
    migration = MigrationContext.configure(connection)

    lock_name = sa.func.sha2(sa.func.concat(sa.func.database(), ":mtx:api-match"), 256)
    if apply and connection.scalar(sa.select(sa.func.get_lock(lock_name, 10))) != 1:
        raise ValueError("Could not acquire the API match schema preparation lock")
    try:
        if migration.get_current_heads() != (baseline.revision,):
            raise ValueError(
                "Initialize the current single baseline before preparing its API match schema"
            )
        inspector = sa.inspect(connection)
        tables = set(inspector.get_table_names())
        if not {"worker_tasks", "requirements", "ai_generation_attempts"} <= tables:
            raise ValueError("Baseline parent objects are missing")
        column = _worker_column(connection)
        if column and (
            not isinstance(column["type"], sa.String)
            or column["type"].length != 64
            or not column["nullable"]
            or column["default"] is not None
        ):
            raise ValueError("Unexpected worker_tasks.required_capability definition")
        incomplete = TABLES - tables
        missing_index = "api_interface_match_runs" in incomplete or INDEX not in {
            item["name"] for item in inspector.get_indexes("api_interface_match_runs")
        }
        if (incomplete or missing_index or column is None) and not apply:
            return False
        if apply:
            ops = Operations(migration)
            if column is None:
                ops.add_column("worker_tasks", baseline.module.api_match_capability_column())
            if incomplete:
                baseline.module.create_api_match_tables(ops, if_not_exists=True)
            if missing_index:
                baseline.module.create_api_match_index(ops)

        def include_name(name, kind, _parents):
            return kind != "table" or name in TABLES

        def include_object(_object, name, kind, _reflected, _compare_to):
            return kind != "table" or name in TABLES

        compare = MigrationContext.configure(
            connection, opts={"include_name": include_name, "include_object": include_object}
        )
        if compare_metadata(compare, Base.metadata):
            raise ValueError("API match tables differ from the current baseline")
        return True
    finally:
        if apply:
            connection.scalar(sa.select(sa.func.release_lock(lock_name)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="Explicit control-plane TOML")
    parser.add_argument("--apply", action="store_true", help="Add missing objects")
    args = parser.parse_args()
    database_url = load_settings(args.config).database_url
    if not database_url:
        parser.error("The explicit config must have a database URL")
    engine = sa.create_engine(database_url.replace("mysql+asyncmy://", "mysql+pymysql://"))
    try:
        with engine.connect() as connection:
            ready = prepare(connection, apply=args.apply)
    finally:
        engine.dispose()
    print("API match schema ready" if ready else "API match schema preparation required")
    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
