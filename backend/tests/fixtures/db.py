"""Database fixtures backed by a shared in-memory SQLite engine."""

from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack

import pytest
from fastapi.datastructures import State
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from quickticket.dependencies.db import AsyncEngineFactory
from quickticket.models import Base
from quickticket.settings import DatabaseSettings, Settings

__all__ = (
    "engine",
    "make_session",
)


@pytest.fixture(scope="session")
async def engine(anyio_backend: str) -> AsyncGenerator[AsyncEngine]:
    settings = Settings(
        _env_file=None,
        db=DatabaseSettings(url="sqlite+aiosqlite:///:memory:"),
    )

    factory = AsyncEngineFactory()
    async with AsyncExitStack() as stack:
        engine = await factory(settings=settings, stack=stack, state=State())

        # Generate schema from models instead of running the migration scripts
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        yield engine


@pytest.fixture
async def make_session(engine: AsyncEngine) -> AsyncGenerator[async_sessionmaker[AsyncSession]]:
    async with engine.begin() as conn:
        try:
            yield async_sessionmaker(
                conn,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            )
        finally:
            await conn.rollback()
