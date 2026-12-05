"""Tests for the cache-aside policy.

Covers the steps every cached external resource shares: reading the cache,
honouring a remembered failure, fetching, parsing, remembering a failure, and
storing the value with a TTL.

"""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from quickticket.cache import ERROR_TTL, Cache, FetchFailed, cache_key, cached_fetch
from tests.fixtures.cache import MakeCache
from tests.fixtures.time import MakeTraveller

Fetch = Callable[[], Awaitable[str]]
Parse = Callable[[str], str]


def make_fetch(text: str = "value") -> tuple[Fetch, list[str]]:
    """Return a fetch callback that yields text, and the list of its calls."""
    calls: list[str] = []

    async def fetch() -> str:
        calls.append(text)
        return text

    return fetch, calls


def make_failing_fetch(message: str) -> tuple[Fetch, list[str]]:
    """Return a fetch callback that fails, and the list of its calls."""
    calls: list[str] = []

    async def fetch() -> str:
        calls.append(message)
        raise FetchFailed(message)

    return fetch, calls


def make_caller(
    cache: Cache,
    fetch: Fetch,
    *,
    parse: Parse = str,
    ttl: timedelta = timedelta(minutes=1),
    status: int = 503,
    detail: str = "Resource is unavailable",
) -> Callable[[], Awaitable[str]]:
    """Return a callback fetching one cached resource, as a dependency would."""

    async def call() -> str:
        return await cached_fetch(
            cache,
            key="resource",
            ttl=ttl,
            fetch=fetch,
            parse=parse,
            status=status,
            detail=detail,
        )

    return call


async def test_cached_fetch_stores_and_reuses_the_value(make_cache: MakeCache) -> None:
    cache = await make_cache()
    fetch, calls = make_fetch("search-key")
    call = make_caller(cache, fetch)

    assert await call() == "search-key"
    assert await cache.get("resource") == "search-key"

    # A second caller shares the cached value instead of fetching again.
    assert await call() == "search-key"
    assert len(calls) == 1


async def test_cached_fetch_expires_the_value_after_ttl(
    make_cache: MakeCache,
    make_traveller: MakeTraveller,
) -> None:
    cache = await make_cache()
    fetch, calls = make_fetch("search-key")
    call = make_caller(cache, fetch, ttl=timedelta(seconds=1))
    traveller = make_traveller(datetime(2024, 1, 1, tzinfo=UTC))

    assert await call() == "search-key"
    assert await call() == "search-key"
    assert len(calls) == 1

    traveller.shift(timedelta(seconds=2))

    assert await call() == "search-key"
    assert len(calls) == 2


async def test_cached_fetch_parses_cached_and_fetched_text(make_cache: MakeCache) -> None:
    cache = await make_cache()
    fetch, calls = make_fetch("search-key")
    call = make_caller(cache, fetch, parse=str.upper)

    assert await call() == "SEARCH-KEY"
    assert await call() == "SEARCH-KEY"
    assert len(calls) == 1


async def test_cached_fetch_memoizes_failures(
    make_cache: MakeCache,
    make_traveller: MakeTraveller,
) -> None:
    cache = await make_cache()
    attempts: list[str] = []

    async def fetch() -> str:
        attempts.append("fetch")
        if len(attempts) == 1:
            raise FetchFailed("Failed to fetch the search-only API key")
        return "search-key"

    call = make_caller(cache, fetch)
    traveller = make_traveller(datetime(2024, 1, 1, tzinfo=UTC))

    with pytest.raises(HTTPException) as failed:
        await call()

    assert failed.value.status_code == 503
    marker = await cache.get("resource")
    assert isinstance(marker, str)
    assert marker.startswith("ERROR: ")
    assert "Failed to fetch the search-only API key" in marker
    assert len(attempts) == 1

    # While the marker lives, the failure is answered without probing again.
    with pytest.raises(HTTPException) as cached:
        await call()

    assert cached.value.status_code == 503
    assert cached.value.detail == "Resource is unavailable"
    assert len(attempts) == 1

    # Once the marker expires, the resource is fetched again and can recover.
    traveller.shift(ERROR_TTL + timedelta(seconds=1))

    assert await call() == "search-key"
    assert len(attempts) == 2


async def test_cached_fetch_memoizes_parse_failures(make_cache: MakeCache) -> None:
    cache = await make_cache()
    fetch, calls = make_fetch("not a key")

    def parse(text: str) -> str:
        raise FetchFailed("malformed response")

    call = make_caller(cache, fetch, parse=parse, status=503, detail="Provider is unavailable")

    with pytest.raises(HTTPException):
        await call()

    marker = await cache.get("resource")
    assert isinstance(marker, str)
    assert "malformed response" in marker
    assert len(calls) == 1

    with pytest.raises(HTTPException):
        await call()

    assert len(calls) == 1


async def test_cached_fetch_memoizes_a_cached_value_that_fails_to_parse(
    make_cache: MakeCache,
) -> None:
    cache = await make_cache()
    fetch, calls = make_fetch("good")
    await cache.set("resource", "bad", expiry=timedelta(minutes=1))

    def parse(text: str) -> str:
        if text == "bad":
            raise FetchFailed("malformed response")
        return text

    call = make_caller(cache, fetch, parse=parse, status=503, detail="Provider is unavailable")

    with pytest.raises(HTTPException):
        await call()

    marker = await cache.get("resource")
    assert isinstance(marker, str)
    assert "malformed response" in marker
    assert len(calls) == 0


async def test_cached_fetch_propagates_unexpected_errors(make_cache: MakeCache) -> None:
    cache = await make_cache()
    calls: list[str] = []

    async def fetch() -> str:
        calls.append("fetch")
        raise RuntimeError("a bug in the callback")

    call = make_caller(cache, fetch)

    with pytest.raises(RuntimeError, match="a bug in the callback"):
        await call()

    # A bug must not be remembered as an unavailable resource.
    assert await cache.get("resource") is None

    with pytest.raises(RuntimeError):
        await call()

    assert len(calls) == 2


async def test_cached_fetch_raises_the_callers_failure(make_cache: MakeCache) -> None:
    cache = await make_cache()
    fetch, _ = make_failing_fetch("internal details")
    await cache.set("resource", "ERROR: internal details (can retry in: 0:01:00)")
    call = make_caller(cache, fetch, status=503, detail="Provider is unavailable")

    with pytest.raises(HTTPException) as failed:
        await call()

    # The marker is for operators, not for clients.
    assert failed.value.status_code == 503
    assert failed.value.detail == "Provider is unavailable"


def test_cache_key_quotes_each_part() -> None:
    key = cache_key("search", "http://search:7700", "key")

    assert key == "search/http%3A%2F%2Fsearch%3A7700/key"


@pytest.mark.parametrize("value", ["ERROR", "ERRORS: not a marker", "ERROR:not a marker"])
async def test_cached_fetch_returns_values_that_merely_look_like_markers(
    make_cache: MakeCache,
    value: str,
) -> None:
    cache = await make_cache()
    fetch, calls = make_fetch("unused")
    await cache.set("resource", value)
    call = make_caller(cache, fetch)

    assert await call() == value
    assert len(calls) == 0
