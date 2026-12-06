"""Database engine, session, and sessionmaker dependencies."""

import logging
import sqlite3
from collections.abc import AsyncGenerator, Mapping
from typing import Annotated, Any, cast

from fastapi import Depends
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from quickticket.dependencies.state import AsyncExitStackDep, SettingsDep, StateDep
from quickticket.errors import ForcedResponse

__all__ = (
    "AsyncEngineDep",
    "AsyncEngineFactory",
    "AsyncSessionDep",
    "AsyncSessionMakerDep",
    "engine_factory",
    "get_async_session",
    "get_async_sessionmaker",
)

log = logging.getLogger(__name__)


class _SQLiteConnection(sqlite3.Connection):
    """SQLite connection that enforces foreign keys.

    ``PRAGMA foreign_keys`` is a no-op inside a transaction, so autocommit
    must be temporarily enabled before executing it.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401 - pass-through
        super().__init__(*args, **kwargs)
        autocommit = self.autocommit
        self.autocommit = True
        self.execute("PRAGMA foreign_keys=ON")
        self.execute("PRAGMA journal_mode=WAL")
        self.autocommit = autocommit


class AsyncEngineFactory:
    def __init__(self, *, engine_args: Mapping[str, Any] | None = None) -> None:
        if engine_args is None:
            engine_args = {}
        self.engine_args = engine_args

    async def __call__(
        self,
        settings: SettingsDep,
        stack: AsyncExitStackDep,
        state: StateDep,
    ) -> AsyncEngine:
        engine = cast(AsyncEngine | None, getattr(state, "engine", None))
        if engine is not None:
            return engine

        url = str(settings.db.url.get_secret_value())

        connect_args: dict[str, Any] = {}
        if url.startswith("sqlite"):
            # https://docs.sqlalchemy.org/en/21/dialects/sqlite.html#enabling-non-legacy-sqlite-transactional-modes-with-the-sqlite3-or-aiosqlite-driver
            connect_args["autocommit"] = False
            connect_args["factory"] = _SQLiteConnection

        state.engine = create_async_engine(url, connect_args=connect_args, **self.engine_args)
        stack.push_async_callback(state.engine.dispose)
        return state.engine


async def get_async_sessionmaker(
    state: StateDep,
    engine: AsyncEngineDep,
) -> async_sessionmaker[AsyncSession]:
    """Return the app-wide session factory.

    ``join_transaction_mode="create_savepoint"`` is used so nested sessions can
    use nested transactions, as a workaround for the engine being a single
    in-memory SQLite connection. Even if SQLite's shared cache mode was used
    (``file:memdb1?mode=memory&cache=shared``), they would still be subject
    to SQLite's write lock.
    """
    make_session = cast(
        async_sessionmaker[AsyncSession] | None,
        getattr(state, "make_session", None),
    )
    if make_session is not None:
        return make_session

    state.make_session = async_sessionmaker(
        engine,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    return state.make_session


async def get_async_session(
    make_session: AsyncSessionMakerDep,
) -> AsyncGenerator[AsyncSession]:
    """Yield a request-scoped session inside a transaction.

    Normal completion commits and exceptions roll back.

    :class:`ForcedResponse` is an... *exception* (hah), since those represent
    intentional responses that need to interrupt the ASGI flow.
    For example, force redirecting after making entity edits.
    """
    async with make_session.begin() as session:
        try:
            yield session
        except ForcedResponse:
            # Response is being sent, assume the caller wants us to commit
            await session.commit()
            raise


engine_factory = AsyncEngineFactory()
AsyncEngineDep = Annotated[AsyncEngine, Depends(engine_factory)]
AsyncSessionDep = Annotated[AsyncSession, Depends(get_async_session, scope="function")]
AsyncSessionMakerDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_async_sessionmaker)]
