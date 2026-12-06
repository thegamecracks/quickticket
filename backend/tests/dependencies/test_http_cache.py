"""Tests for the Cache-Control dependency.

A route declares one directive and the dependency writes it to the response, so
these tests pin the directive syntax and the single-writer behaviour that
``preserve_headers`` would otherwise turn into a merged header.

"""

from collections.abc import Callable

import pytest
from fastapi import Response

from quickticket.dependencies.http_cache import (
    IMAGE_TTL,
    CacheControl,
    MaxAge,
    NoStore,
    get_cache_control,
)
from quickticket.dependencies.images import PRESIGNED_URL_EXPIRY


async def run_dependency(
    response: Response,
    declare: Callable[[CacheControl], None],
) -> None:
    """Drive the dependency the way FastAPI does for one request."""
    generator = get_cache_control(response)
    cache_control = await anext(generator)
    declare(cache_control)
    with pytest.raises(StopAsyncIteration):
        await anext(generator)


def test_no_store_directive() -> None:
    assert str(NoStore()) == "no-store"


def test_max_age_directive() -> None:
    assert str(MaxAge(seconds=15, stale_while_revalidate=45)) == (
        "private, max-age=15, stale-while-revalidate=45"
    )


def test_max_age_without_stale_while_revalidate() -> None:
    assert str(MaxAge(seconds=300)) == "private, max-age=300"


def test_image_freshness_stays_under_the_presigned_url_lifetime() -> None:
    # A client that reuses a cached redirect must not follow it after the URL it
    # points at has expired.
    assert PRESIGNED_URL_EXPIRY.total_seconds() > IMAGE_TTL


async def test_undeclared_policy_sends_no_header() -> None:
    response = Response()

    await run_dependency(response, lambda cache_control: None)

    assert "Cache-Control" not in response.headers


async def test_declared_policy_is_written() -> None:
    response = Response()

    await run_dependency(response, lambda cache_control: cache_control.no_store())

    assert response.headers["Cache-Control"] == "no-store"


async def test_last_declaration_wins() -> None:
    response = Response()

    def declare(cache_control: CacheControl) -> None:
        cache_control.no_store()
        cache_control.cache_for(15)

    await run_dependency(response, declare)

    assert response.headers["Cache-Control"] == "private, max-age=15"


async def test_existing_header_is_overwritten() -> None:
    # preserve_headers appends headers from FastAPI's temporary response onto the
    # real one, so a second writer would produce "no-store, private, max-age=15".
    response = Response(headers={"Cache-Control": "no-store"})

    await run_dependency(response, lambda cache_control: cache_control.cache_for(15))

    assert response.headers.getlist("Cache-Control") == ["private, max-age=15"]
