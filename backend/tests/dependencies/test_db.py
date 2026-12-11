"""Tests for database engine and session dependencies."""

from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

import pytest
from fastapi import FastAPI, Response
from fastapi.datastructures import State
from httpx2 import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.sql.functions import count

from quickticket.dependencies.auth import get_user
from quickticket.dependencies.db import (
    AsyncEngineFactory,
    AsyncSessionMakerDep,
    engine_factory,
    get_async_session,
    get_async_sessionmaker,
)
from quickticket.errors import ForcedResponse
from quickticket.models import User
from quickticket.settings import DatabaseSettings, Settings


async def test_engine_factory_reuses_engine(stack: AsyncExitStack, state: State) -> None:
    settings = Settings(
        _env_file=None,
        db=DatabaseSettings(url="sqlite+aiosqlite:///:memory:"),
    )

    engine_factory = AsyncEngineFactory()
    engine_1 = await engine_factory(settings=settings, stack=stack, state=state)
    engine_2 = await engine_factory(settings=settings, stack=stack, state=state)

    assert engine_1 is engine_2


async def test_nested_sessions_share_a_file_sqlite_connection(
    client: AsyncClient,
    app: FastAPI,
    stack: AsyncExitStack,
    state: State,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Nested sessions must not open a second write connection on SQLite.

    File-backed SQLite permits only one writer at a time. An engine-bound
    sessionmaker opens a second connection for the inner session, so the inner
    write blocks on the outer write and fails with ``database is locked``.
    The request-scoped SQLite sessionmaker must instead share one connection
    and use savepoints for nested sessions.
    """
    settings = Settings(
        _env_file=None,
        db=DatabaseSettings(url=f"sqlite+aiosqlite:///{tmp_path / 'quickticket.db'}"),
    )
    file_engine = await AsyncEngineFactory()(settings=settings, stack=stack, state=state)
    async with file_engine.begin() as conn:
        await conn.execute(text("CREATE TABLE probe_nested (id INTEGER PRIMARY KEY, value TEXT)"))

    # Use the real per-request sessionmaker instead of the in-memory fixture.
    monkeypatch.delitem(app.dependency_overrides, get_async_sessionmaker)
    monkeypatch.setitem(app.dependency_overrides, engine_factory, lambda: file_engine)
    # The probe route needs no authenticated user, and the file database has no users table.
    monkeypatch.setitem(app.dependency_overrides, get_user, lambda: None)

    async def nested_write(make_session: AsyncSessionMakerDep) -> dict[str, list[str]]:
        async with make_session.begin() as outer:
            await outer.execute(text("INSERT INTO probe_nested (value) VALUES ('outer')"))
            async with make_session.begin() as inner:
                await inner.execute(text("INSERT INTO probe_nested (value) VALUES ('inner')"))

        async with make_session.begin() as session:
            result = await session.execute(text("SELECT value FROM probe_nested ORDER BY id"))
        return {"values": list(result.scalars())}

    app.add_api_route("/probe/nested-write", nested_write, methods=["GET"])
    try:
        response = await client.get("/probe/nested-write")
        assert response.status_code == 200
        assert response.json() == {"values": ["outer", "inner"]}
    finally:
        app.router.routes = [
            route
            for route in app.router.routes
            if getattr(route, "path", None) != "/probe/nested-write"
        ]


enter_get_async_session = asynccontextmanager(get_async_session)


def create_user() -> User:
    return User(
        display_name="Test User",
        first_name="Test",
        last_name="User",
        email="test.user@example.com",
    )


async def count_users(session: AsyncSession) -> int:
    ret = await session.scalar(select(count()).select_from(User))
    assert ret is not None
    return ret


async def test_get_async_session_commits(
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    async with enter_get_async_session(make_session) as session:
        session.add(create_user())

    async with make_session.begin() as session:
        assert await count_users(session) == 1


async def test_get_async_session_rolls_back_on_error(
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    with pytest.raises(RuntimeError, match=r"^rollback$"):  # noqa: PT012
        async with enter_get_async_session(make_session) as session:
            session.add(create_user())
            raise RuntimeError("rollback")

    async with make_session.begin() as session:
        assert await count_users(session) == 0


async def test_get_async_session_commits_on_forced_response(
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    forced_response = ForcedResponse(Response())

    with pytest.raises(ForcedResponse) as exc_info:  # noqa: PT012
        async with enter_get_async_session(make_session) as session:
            session.add(create_user())
            raise forced_response

    assert exc_info.value is forced_response
    async with make_session.begin() as session:
        assert await count_users(session) == 1


async def test_get_async_session_returns_aware_datetimes(
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    async with enter_get_async_session(make_session) as session:
        session.add(create_user())

    async with make_session.begin() as session:
        user = await session.scalar(select(User))
        assert user is not None
        # The TZDateTime converter coerces the database's naive timestamps.
        assert user.created_at.tzinfo is not None


async def test_postgres_sessionmaker_is_bound_to_the_engine() -> None:
    engine = create_async_engine("postgresql+psycopg://user:pass@localhost:5432/quickticket")
    try:
        generator = get_async_sessionmaker(engine)
        sessionmaker = await anext(generator)
        await generator.aclose()

        session = sessionmaker()
        assert session.bind is engine
    finally:
        await engine.dispose()
