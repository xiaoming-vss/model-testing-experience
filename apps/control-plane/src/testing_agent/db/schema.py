"""Initialize the single baseline or prepare its test-data structures in place."""

from __future__ import annotations

import argparse
from pathlib import Path

import sqlalchemy as sa
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Connection
from sqlalchemy.engine.interfaces import ReflectedColumn
from sqlalchemy.engine.reflection import Inspector

from alembic import command
from testing_agent.core.config import load_settings
from testing_agent.db.governance import BASELINE_LOCK, REVISION, describe, plan
from testing_agent.models import Base

ITEMS = "api_collection_run_items"
VERSIONS = "test_data_versions"


def migration_config() -> Config:
    project = Path.cwd()
    config = Config(str(project / "alembic.ini"))
    config.set_main_option("script_location", str(project / "alembic"))
    return config


def _check_column(connection: Connection, actual: ReflectedColumn, expected: sa.Column) -> None:
    if (
        actual["type"].compile(dialect=connection.dialect)
        != expected.type.compile(dialect=connection.dialect)
        or actual["nullable"] != expected.nullable
        or actual["default"] is not None
    ):
        raise ValueError(f"Unexpected definition of {expected.table.name}.{expected.name}")


def _missing_version_constraints(
    inspector: Inspector, connection: Connection
) -> tuple[list[tuple[str, list[str]]], bool]:
    expected = Base.metadata.tables[VERSIONS]
    actual = {column["name"]: column for column in inspector.get_columns(VERSIONS)}
    if set(actual) != set(expected.columns.keys()):
        raise ValueError(f"Unexpected columns in {VERSIONS}")
    for col in expected.columns:
        _check_column(connection, actual[col.name], col)
    if inspector.get_pk_constraint(VERSIONS)["constrained_columns"] != ["id"] or not actual[
        "id"
    ].get("autoincrement"):
        raise ValueError(f"Unexpected primary key in {VERSIONS}")
    uniques = {
        key["name"]: key["column_names"] for key in inspector.get_unique_constraints(VERSIONS)
    }
    missing = []
    for constraint in expected.constraints:
        if isinstance(constraint, sa.UniqueConstraint):
            name, columns = str(constraint.name), list(constraint.columns.keys())
            if name not in uniques:
                missing.append((name, columns))
            elif uniques[name] != columns:
                raise ValueError(f"Unexpected unique constraint {name}")
    fk_name = "fk_test_data_versions_file_id_stored_files"
    fk = next(
        (item for item in inspector.get_foreign_keys(VERSIONS) if item["name"] == fk_name), None
    )
    if fk and (
        fk["constrained_columns"] != ["file_id"]
        or fk["referred_table"] != "stored_files"
        or fk["referred_columns"] != ["file_id"]
        or fk["referred_schema"] is not None
        or fk["options"]
    ):
        raise ValueError(f"Unexpected foreign key {fk_name}")
    return sorted(missing), fk is None


def _prepare_test_data(connection: Connection, config: Config, *, sync: bool) -> bool:
    migration = MigrationContext.configure(connection)
    baseline = ScriptDirectory.from_config(config).get_revision(REVISION)
    if baseline is None or migration.get_current_heads() != (REVISION,):
        raise ValueError(f"Test-data schema preparation requires the stamped {REVISION} baseline")
    inspector = sa.inspect(connection)
    tables = set(inspector.get_table_names())
    if not {"stored_files", ITEMS} <= tables:
        raise ValueError("Baseline parent tables are missing")
    columns = {col["name"]: col for col in inspector.get_columns(ITEMS)}
    snapshot = Base.metadata.tables[ITEMS].c.files_snapshot
    if snapshot.name in columns:
        _check_column(connection, columns[snapshot.name], snapshot)

    storage_ddl = []
    storage = Base.metadata.tables["stored_files"]
    storage_columns = {col["name"]: col for col in inspector.get_columns(storage.name)}
    for name in ("purpose", "resource_type"):
        if name not in storage_columns:
            raise ValueError(f"Missing baseline column {storage.name}.{name}")
        actual, expected = storage_columns[name], storage.c[name]
        _check_column(connection, actual, expected)
        if actual["comment"] != expected.comment:
            storage_ddl.append((expected, actual))

    missing_table = VERSIONS not in tables
    uniques, missing_fk = (
        ([], False) if missing_table else _missing_version_constraints(inspector, connection)
    )
    missing_snapshot = snapshot.name not in columns
    if not any((missing_table, missing_snapshot, uniques, missing_fk, storage_ddl)):
        return True
    if not sync:
        return False
    ops = Operations(migration)
    if missing_table:
        baseline.module.create_test_data_versions(ops)
    if missing_snapshot:
        ops.add_column(ITEMS, baseline.module.api_collection_files_snapshot_column())
    for name, keys in uniques:
        ops.create_unique_constraint(name, VERSIONS, keys)
    if missing_fk:
        ops.create_foreign_key(
            "fk_test_data_versions_file_id_stored_files",
            VERSIONS,
            "stored_files",
            ["file_id"],
            ["file_id"],
        )
    for column, actual in storage_ddl:
        ops.alter_column(
            storage.name,
            column.name,
            comment=column.comment,
            existing_type=actual["type"],
            existing_nullable=False,
            existing_server_default=None,
        )
    return _prepare_test_data(connection, config, sync=False)


def prepare_test_data(connection: Connection, config: Config, *, sync: bool = False) -> bool:
    if connection.dialect.name != "mysql":
        raise ValueError("Test-data baseline preparation requires MySQL")
    if not sync:
        return _prepare_test_data(connection, config, sync=False)
    if connection.scalar(sa.select(sa.func.get_lock(BASELINE_LOCK, 10))) != 1:
        raise ValueError("Could not acquire the test-data schema lock")
    try:
        return _prepare_test_data(connection, config, sync=True)
    finally:
        connection.scalar(sa.select(sa.func.release_lock(BASELINE_LOCK)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check", action="store_true", help="Check a stamped MySQL database without changes"
    )
    mode.add_argument(
        "--sync-test-data",
        action="store_true",
        help="Add only the missing test-data structures on a stamped MySQL database",
    )
    args = parser.parse_args()
    url = load_settings().database_url
    if not url:
        parser.error("Configure the database URL in APP_CONF")
    engine = sa.create_engine(url.replace("mysql+asyncmy://", "mysql+pymysql://"))
    config = migration_config()
    try:
        if not (args.check or args.sync_test_data):
            with engine.begin() as connection:
                if connection.dialect.name == "mysql":
                    heads = MigrationContext.configure(connection).get_current_heads()
                    if not heads and set(sa.inspect(connection).get_table_names()) - {
                        "alembic_version"
                    }:
                        raise ValueError(
                            "Initialize an empty database or follow the baseline stamp procedure"
                        )
                config.attributes["connection"] = connection
                command.upgrade(config, "head")
        if engine.dialect.name == "mysql" or args.check or args.sync_test_data:
            with engine.connect() as connection:
                if args.check:
                    changes = plan(connection)
                    if changes:
                        print(describe(changes))
                        return 1
                if not prepare_test_data(connection, config, sync=args.sync_test_data):
                    print("Test-data schema incomplete. See deployment guide for --sync-test-data.")
                    return 1
            print("Test-data schema ready")
        return 0
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
