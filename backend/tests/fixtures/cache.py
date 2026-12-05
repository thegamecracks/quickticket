"""Fixtures for building the in-memory cache used between fetches."""

from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack

import pytest
from fastapi.datastructures import State

from quickticket.cache import Cache
from quickticket.dependencies.cache import get_cache
from quickticket.settings import CacheSettings, Settings

__all__ = (
    "MakeCache",
    "make_cache",
)

MakeCache = Callable[[], Awaitable[Cache]]
"""Build the in-memory cache the app uses between fetches."""


@pytest.fixture
async def make_cache(stack: AsyncExitStack) -> MakeCache:
    """Return a factory building the in-memory cache the app uses between fetches."""

    async def make() -> Cache:
        return await get_cache(
            state=State(),
            stack=stack,
            settings=Settings(_env_file=None, cache=CacheSettings(url="sqlite:///:memory:")),
        )

    return make
