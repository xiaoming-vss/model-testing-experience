from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from testing_agent.core.config import Settings, get_settings
from testing_agent.db.health import observe


def create_engine(settings: Settings) -> AsyncEngine:
    """Build an engine for an explicit configuration, used by operational CLIs."""
    options = (
        {}
        if settings.database_url.startswith("sqlite")
        else {
            "pool_size": settings.db_pool_size,
            "max_overflow": settings.db_max_overflow,
            "pool_use_lifo": True,
            "pool_recycle": settings.db_pool_recycle_seconds,
            "pool_timeout": settings.db_pool_timeout_seconds,
        }
    )
    engine = create_async_engine(settings.database_url, pool_pre_ping=True, **options)
    observe(engine.sync_engine)
    return engine


def create_sessions(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


_settings = get_settings()
if not _settings.database_url.strip():
    raise RuntimeError(
        "data.db.user.dsn is required; run `python3 scripts/manage.py configure --mode local` "
        "or set the DSN in config/platform.toml"
    )
_engine = create_engine(_settings)
AsyncSessionLocal = create_sessions(_engine)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with AsyncSessionLocal() as session:
        yield session
