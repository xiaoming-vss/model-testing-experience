"""Database-specific transaction preparation for portable savepoints."""


def ensure_outer_transaction(session, *, write: bool = False) -> None:
    """Start SQLite's outer transaction before a savepoint or a locked read."""
    connection = session.connection()
    if (
        connection.dialect.name == "sqlite"
        and not connection.connection.driver_connection.in_transaction
    ):
        connection.exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")
