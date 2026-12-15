"""A non-pooled MySQL connection owns the scheduler lock for its entire term."""

import asyncio
import hashlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool


class LeadershipLost(Exception):
    pass


async def owns_lock(connection: AsyncConnection, name: str) -> bool:
    async with asyncio.timeout(5):
        return bool(
            await connection.scalar(
                text("SELECT IS_USED_LOCK(:name) = CONNECTION_ID()"), {"name": name}
            )
        )


@asynccontextmanager
async def election(dsn: str) -> AsyncIterator[tuple[AsyncConnection, str] | None]:
    engine = create_async_engine(dsn, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            async with asyncio.timeout(5):
                database = str(await connection.scalar(text("SELECT DATABASE()")))
                name = "mtx.scheduler." + hashlib.sha256(database.encode()).hexdigest()[:40]
                acquired = await connection.scalar(
                    text("SELECT GET_LOCK(:name, 0)"), {"name": name}
                )
            yield (connection, name) if acquired == 1 else None
            # Closing a NullPool connection releases the lock, including on cancellation.
    finally:
        await engine.dispose()
