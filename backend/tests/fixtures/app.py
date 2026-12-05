"""Fixtures that build and run the app under test."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack
from typing import TYPE_CHECKING

import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from fastapi.datastructures import State
from fastapi_injectable import cleanup_all_exit_stacks, clear_dependency_cache
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from quickticket.app import create_app_from_settings
from quickticket.dependencies.auth import get_user
from quickticket.dependencies.db import engine_factory, get_async_sessionmaker
from quickticket.dependencies.store import Store, get_object_store
from quickticket.models import Location, Point, User
from quickticket.settings import (
    CacheSettings,
    DatabaseSettings,
    FrontendSettings,
    LogSettings,
    OpenAPISettings,
    S3Settings,
    SecuritySettings,
    Settings,
)

if TYPE_CHECKING:
    from tests.fixtures.auth import AuthController

__all__ = (
    "anyio_backend",
    "app",
    "client",
    "create_base_app",
    "stack",
    "state",
)


@pytest.fixture
def state() -> State:
    return State()


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def stack() -> AsyncGenerator[AsyncExitStack]:
    async with AsyncExitStack() as stack:
        yield stack


def create_base_app(override: Settings | None = None) -> FastAPI:
    base = Settings(
        _env_file=None,
        cache=CacheSettings(url="sqlite:///:memory:"),
        # The database URL is intentionally broken to raise the exception:
        #
        #     sqlalchemy.exc.ArgumentError: Could not parse SQLAlchemy URL from given URL string
        #
        # Using dependency overrides, there should not be any calls to AsyncEngineFactory()
        # other than our fixture which makes in-memory databases pre-initialized with our schema.
        db=DatabaseSettings(url="sqlite+aiosqlite:/"),
        frontend=FrontendSettings(builtin=False),
        log=LogSettings(debug=False, profiling=False),
        openapi=OpenAPISettings(url=None),
        s3=S3Settings(
            url="memory:///",
            region="us-east-1",
            access_key="test-access-key",
            secret_key="test-secret-key",  # noqa: S106
        ),
        security=SecuritySettings(allowed_hosts=["*"]),
    )

    if override is not None:
        merged = {**base.model_dump(exclude_unset=True), **override.model_dump(exclude_unset=True)}
        settings = Settings.model_validate(merged)
    else:
        settings = base

    return create_app_from_settings(settings)


@pytest.fixture(scope="session")
def _base_app() -> FastAPI:
    # This caches the base ASGI app per test session which drastically improves performance.
    # Tests use the app fixture which supplies per-function fixtures like the engine.
    return create_base_app()


@pytest.fixture
async def app(
    monkeypatch: pytest.MonkeyPatch,
    _base_app: FastAPI,
    state: State,
    stack: AsyncExitStack,
    engine: AsyncEngine,
    make_session: async_sessionmaker[AsyncSession],
    auth: AuthController,
    store: Store,
) -> AsyncGenerator[FastAPI]:
    for k in _base_app.state:
        state[k] = _base_app.state[k]
    monkeypatch.setattr(_base_app, "state", state)

    overrides = _base_app.dependency_overrides
    monkeypatch.setitem(overrides, engine_factory, lambda: engine)
    monkeypatch.setitem(overrides, get_async_sessionmaker, lambda: make_session)
    monkeypatch.setitem(overrides, get_object_store, lambda: store)
    monkeypatch.setitem(overrides, get_user, auth.get_user)

    async with make_session.begin() as session:
        auth.user = User(
            display_name="Test User",
            first_name="Test",
            last_name="User",
            email="test.user@example.com",
            locations=[
                Location(
                    display_name="Test Location",
                    formatted_address="123 Test Street, Testville, ON K1A 0A1, Canada",
                    location_coords=Point(lat=45.4215, lng=-75.6972),
                ),
            ],
        )
        session.add(auth.user)

    monkeypatch.setattr("quickticket.app.AsyncExitStack", lambda: stack)
    try:
        async with LifespanManager(_base_app):
            yield _base_app
    finally:
        # Reset dependencies for @injectable functions
        # https://github.com/JasperSui/fastapi-injectable/blob/v1.6.2/src/fastapi_injectable/pytest_plugin.py
        await cleanup_all_exit_stacks()
        await clear_dependency_cache()


# https://fastapi.tiangolo.com/advanced/async-tests/
@pytest.fixture
async def client(app: FastAPI) -> AsyncGenerator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app), base_url="https://test") as client:
        yield client
