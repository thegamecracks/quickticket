"""Tests for cache backends and the cache dependency."""

from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from typing import cast
from unittest.mock import AsyncMock

import aiosqlite
import pytest
from fastapi.datastructures import State
from redis.asyncio import Redis

from quickticket.cache import Cache, RedisCache, SQLiteCache
from quickticket.dependencies.cache import get_cache
from quickticket.settings import CacheSettings, Settings
from tests.fixtures.time import MakeTraveller


async def test_sqlite_cache() -> None:
    async with AsyncExitStack() as stack:
        cache = await get_cache(
            state=State(),
            stack=stack,
            settings=Settings(cache=CacheSettings(url="sqlite:///:memory:")),
        )
        async with cache:
            assert await cache.get("a") is None

            await cache.set("a", "Hello world!")
            assert await cache.get("a") is not None

            await cache.set("a", "Hello world!")
            assert await cache.pop("a") == "Hello world!"
            assert await cache.get("a") is None

    assert isinstance(cache, SQLiteCache)
    with pytest.raises(ValueError, match="no active connection"):
        await cache.client.rollback()


async def test_sqlite_cache_expiry(make_traveller: MakeTraveller) -> None:
    async with AsyncExitStack() as stack:
        cache = await get_cache(
            state=State(),
            stack=stack,
            settings=Settings(cache=CacheSettings(url="sqlite:///:memory:")),
        )
        async with cache:
            traveller = make_traveller(datetime(2024, 1, 1, tzinfo=UTC))
            await cache.set("a", "Hello world!", expiry=timedelta(seconds=1))
            assert await cache.get("a") == "Hello world!"

            traveller.shift(timedelta(seconds=2))
            assert await cache.get("a") is None


def _make_cache(backend: str) -> tuple[Cache, AsyncMock]:
    if backend == "sqlite":
        client = AsyncMock(spec=aiosqlite.Connection)
        return SQLiteCache(cast(aiosqlite.Connection, client)), client

    client = AsyncMock(spec=Redis)
    return RedisCache(cast(Redis, client)), client


@pytest.mark.parametrize("backend", ["sqlite", "redis"])
@pytest.mark.parametrize(
    "expiry",
    [
        pytest.param(timedelta(), id="zero"),
        pytest.param(timedelta(seconds=-1), id="negative"),
        pytest.param(timedelta(milliseconds=500), id="sub-second"),
    ],
)
async def test_cache_rejects_expiry_under_one_second(backend: str, expiry: timedelta) -> None:
    cache, client = _make_cache(backend)

    with pytest.raises(ValueError, match="expiry must be at least 1 second"):
        await cache.set("key", "value", expiry=expiry)

    # Validation runs before the backend is touched, whichever call it would use.
    assert client.mock_calls == []
