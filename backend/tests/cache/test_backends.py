"""Tests for cache backends and the cache dependency."""

from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from typing import cast
from unittest.mock import AsyncMock

import aiosqlite
import pytest
from fastapi.datastructures import State
from redis.asyncio import Redis
from redis.asyncio.connection import SSLConnection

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
            assert await cache.pop("a") is None
            assert await cache.delete("a") is False

            await cache.set("b", "Hello world!")
            assert await cache.delete("b") is True
            assert await cache.get("b") is None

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


async def test_redis_cache_adapter() -> None:
    client = AsyncMock(spec=Redis)
    client.get = AsyncMock(return_value="value")
    client.set = AsyncMock()
    client.delete = AsyncMock(return_value=1)
    client.getdel = AsyncMock(return_value=None)
    cache = RedisCache(cast(Redis, client))

    async with cache as entered:
        assert entered is cache
        assert await cache.get("a") == "value"
        await cache.set("a", "value", expiry=timedelta(seconds=5))
        assert await cache.delete("a") is True
        assert await cache.pop("a") is None

    client.get.assert_awaited_once_with("a")
    client.set.assert_awaited_once_with("a", "value", ex=timedelta(seconds=5))
    client.delete.assert_awaited_once_with("a")
    client.getdel.assert_awaited_once_with("a")


async def test_redis_cache_delete_reports_missing_key() -> None:
    client = AsyncMock(spec=Redis)
    client.delete = AsyncMock(return_value=0)
    cache = RedisCache(cast(Redis, client))

    assert await cache.delete("missing") is False


async def test_get_cache_uses_redis_url() -> None:
    async with AsyncExitStack() as stack:
        cache = await get_cache(
            state=State(),
            stack=stack,
            settings=Settings(
                _env_file=None,
                cache=CacheSettings(url="rediss://user:pass@localhost:6379/0"),
            ),
        )

        assert isinstance(cache, RedisCache)
        kwargs = cache.client.connection_pool.connection_kwargs
        assert kwargs["host"] == "localhost"
        assert kwargs["port"] == 6379
        assert kwargs["username"] == "user"
        assert kwargs["password"] == "pass"  # noqa: S105
        assert cache.client.connection_pool.connection_class is SSLConnection
        assert kwargs["decode_responses"] is True


async def test_get_cache_rejects_unsupported_scheme() -> None:
    async with AsyncExitStack() as stack:
        with pytest.raises(ValueError, match="Unsupported url scheme for cache: memory"):
            await get_cache(
                state=State(),
                stack=stack,
                settings=Settings(
                    _env_file=None,
                    cache=CacheSettings(url="memory:///"),
                ),
            )


async def test_get_cache_reuses_backend_from_state() -> None:
    state = State()
    cached = cast(Cache, object())
    state.cache = cached

    async with AsyncExitStack() as stack:
        assert (
            await get_cache(
                state=state,
                stack=stack,
                settings=Settings(_env_file=None),
            )
            is cached
        )
