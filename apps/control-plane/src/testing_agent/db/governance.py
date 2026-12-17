"""Read-only inspection and deliberately limited pre-release MySQL repairs."""

import re
from typing import Any

import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.orm import Session

from testing_agent.models import Base
from testing_agent.repositories.run_archive import DETAILS, unpack

REVISION = "20261103_0001"
BASELINE_LOCK = sa.func.sha2(sa.func.concat(sa.func.database(), ":mtx:test-data-schema"), 256)
metadata = Base.metadata


def baseline(conn: sa.Connection) -> MigrationContext:
    ctx = MigrationContext.configure(conn, opts={"compare_type": True})
    if conn.dialect.name != "mysql" or ctx.get_current_heads() != (REVISION,):
        raise ValueError("Expected stamped pre-release MySQL")
    return ctx


def normalize(sql: Any) -> str:
    return re.sub(r"[`\s()]|_utf8mb4", "", str(sql).lower())


def plan(conn: sa.Connection) -> list[tuple[str, Any]]:
    ctx = baseline(conn)
    inspector = sa.inspect(conn)
    names = set(inspector.get_table_names())
    result: list[tuple[str, Any]] = []
    for entry in compare_metadata(ctx, metadata):
        for change in entry if isinstance(entry, list) else [entry]:
            kind = change[0]
            item = change[-1]
            if kind == "add_table" and item.name in {
                "worker_nodes",
                "project_dispatch",
                "agent_grants",
                "agent_generation_runs",
                "agent_candidate_checks",
                "agent_creation_receipts",
                "agent_grant_actions",
                "agent_device_requests",
                "agent_audit_events",
                *(d.__tablename__ for d, _ in DETAILS.values()),
            }:
                result.append((kind, item))
            elif (
                kind == "add_column"
                and item.name == "details_archived"
                and item.table.name in {m.__tablename__ for m in DETAILS}
            ):
                result.append((kind, item))
            elif kind == "add_column" and (item.table.name, item.name) in {
                ("worker_tasks", "project_id"),
                ("worker_tasks", "traceparent"),
                ("integration_jobs", "traceparent"),
            }:
                result.append((kind, item))
            elif kind == "modify_comment" and change[2:4] == (
                "worker_tasks",
                "required_capability",
            ):
                result.append((kind, metadata.tables["worker_tasks"].c.required_capability))
            elif kind == "add_index" and not item.unique:
                if item.table.name in names:
                    result.append((kind, item))
            elif kind == "add_fk" and item.name == "fk_dispatch_project":
                result.append((kind, item))
            else:
                result.append(
                    (
                        "blocked:" + kind,
                        str(change[2])
                        if kind.startswith("modify")
                        else getattr(item, "name", "unknown"),
                    )
                )
    for table in metadata.sorted_tables:
        if table.name not in names:
            continue
        if inspector.get_pk_constraint(table.name)["constrained_columns"] != list(
            table.primary_key.columns.keys()
        ):
            result.append(("blocked:primary_key", table.name))
        actual = {
            c["name"]: normalize(c["sqltext"]) for c in inspector.get_check_constraints(table.name)
        }
        for check in table.constraints:
            if isinstance(check, sa.CheckConstraint):
                if check.name not in actual:
                    result.append(("add_check", check))
                elif normalize(check.sqltext) != actual.pop(check.name):
                    result.append(("blocked:check", check.name))
        result.extend(("blocked:unexpected_check", key) for key in actual)
    return result


def describe(changes: list[tuple[str, Any]]) -> list[str]:
    lines = []
    for kind, obj in changes:
        table = getattr(getattr(obj, "table", None), "name", "")
        name = getattr(obj, "name", obj)
        lines.append(f"{kind} {table}.{name}" if table else f"{kind} {name}")
    return lines


def integrity(conn: sa.Connection) -> dict[str, int]:
    inspector = sa.inspect(conn)
    present = {
        name: {c["name"] for c in inspector.get_columns(name)}
        for name in inspector.get_table_names()
        if name in metadata.tables
    }
    issues = {}
    for table in metadata.sorted_tables:
        if table.name not in present:
            continue
        for key in table.constraints:
            if (
                isinstance(key, (sa.UniqueConstraint, sa.ForeignKeyConstraint))
                and not set(key.columns.keys()) <= present[table.name]
            ):
                continue
            if isinstance(key, sa.ForeignKeyConstraint):
                target = key.referred_table
                if target.name not in present:
                    continue
                parent = target.alias()
                match = sa.and_(*(parent.c[e.column.name] == e.parent for e in key.elements))
                stmt = (
                    sa.select(sa.func.count())
                    .select_from(table)
                    .where(
                        *(c.is_not(None) for c in key.columns),
                        ~sa.exists().select_from(parent).where(match),
                    )
                )
            elif isinstance(key, sa.CheckConstraint):
                stmt = (
                    sa.select(sa.func.count())
                    .select_from(table)
                    .where(sa.text(f"NOT ({key.sqltext})"))
                )
            elif isinstance(key, sa.UniqueConstraint):
                groups = (
                    sa.select(*key.columns)
                    .where(*(c.is_not(None) for c in key.columns))
                    .group_by(*key.columns)
                    .having(sa.func.count() > 1)
                )
                stmt = sa.select(sa.func.count()).select_from(groups.subquery())
            else:
                continue
            count = conn.scalar(stmt)
            if count:
                issues[str(key.name)] = int(count)
    with Session(conn) as session:
        for model, (archive, fields) in DETAILS.items():
            has_flag = "details_archived" in present.get(model.__tablename__, set())
            has_table = archive.__tablename__ in present
            if has_flag:
                found = sa.exists().where(archive.owner_id == model.id) if has_table else sa.false()
                count = session.scalar(
                    sa.select(sa.func.count())
                    .select_from(model)
                    .where(model.details_archived != found)
                )
                if count:
                    issues[model.__tablename__] = count
            if has_table:
                for detail in session.scalars(sa.select(archive).execution_options(yield_per=10)):
                    if not has_flag:
                        raise ValueError("Archive without owner flag")
                    unpack(detail, fields)
    return issues


def sync(conn: sa.Connection) -> list[str]:
    ctx = baseline(conn)
    ops = Operations(ctx)
    lock = BASELINE_LOCK
    if conn.scalar(sa.select(sa.func.get_lock(lock, 10))) != 1:
        raise ValueError("Schema busy")
    try:
        changes = plan(conn)
        if any(kind.startswith("blocked") for kind, _ in changes) or integrity(conn):
            raise ValueError("Unsafe schema or data. Review db plan and db integrity")
        for kind, obj in changes:
            if kind == "add_table":
                metadata.tables[obj.name].create(conn)
            elif kind == "add_column":
                ops.add_column(
                    obj.table.name,
                    sa.Column(
                        obj.name,
                        obj.type,
                        nullable=obj.nullable,
                        server_default=None if obj.nullable else "0",
                        comment=obj.comment,
                    ),
                )
            elif kind == "modify_comment":
                ops.alter_column(
                    obj.table.name,
                    obj.name,
                    existing_type=obj.type,
                    existing_nullable=obj.nullable,
                    comment=obj.comment,
                )
            elif kind == "add_index":
                obj.create(conn)
            elif kind in ("add_fk", "add_check"):
                conn.execute(sa.schema.AddConstraint(obj))
            else:
                raise ValueError("Unsupported operation")
        remaining = plan(conn)
        if remaining or integrity(conn):
            raise ValueError(f"Post-sync verification failed: {describe(remaining)}")
        return describe(changes)
    finally:
        conn.scalar(sa.select(sa.func.release_lock(lock)))


def indexes() -> dict[str, Any]:
    result = {}
    for table in metadata.sorted_tables:
        result[table.name] = {
            str(key.name): list(key.columns.keys())
            for key in [*table.constraints, *table.indexes]
            if isinstance(
                key,
                (sa.UniqueConstraint, sa.ForeignKeyConstraint, sa.Index, sa.PrimaryKeyConstraint),
            )
        }
    return result


def verify_restored_database(url: str) -> None:
    engine = sa.create_engine(
        sa.make_url(url).set(drivername="mysql+pymysql"), hide_parameters=True
    )
    try:
        with engine.connect() as conn:
            names = set(sa.inspect(conn).get_table_names())
            if (
                not set(metadata.tables) <= names
                or ("alembic_version" in names and plan(conn))
                or integrity(conn)
            ):
                raise ValueError("Restored database failed schema or integrity verification")
    finally:
        engine.dispose()
