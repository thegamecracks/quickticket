"""Tests for search dependencies.

Covers scoping the cache key to the Meilisearch instance, sharing the
search-only key across workers (including cached failures and expiry), and the
request-scoped indexer's dispatch behavior.

"""

import logging
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID

import httpx2
import pytest
from fastapi import HTTPException
from fastapi.datastructures import State

from quickticket.cache import Cache
from quickticket.dependencies.cache import get_cache
from quickticket.dependencies.search import (
    SearchIndexer,
    _get_search_cache_key,
    get_search_key,
)
from quickticket.models import Event, EventID
from quickticket.settings import CacheSettings, SearchSettings, Settings
from tests.conftest import MakeTraveller, MockSearchTransport, respond_with_key

FIRST_EVENT_ID = EventID(UUID("11111111-1111-4111-8111-111111111111"))
SECOND_EVENT_ID = EventID(UUID("22222222-2222-4222-8222-222222222222"))


def make_event(event_id: EventID) -> Event:
    starts_at = datetime.now(UTC)
    return Event(
        id=event_id,
        display_name="Test Event",
        description="An event for testing.",
        category="Music",
        starts_at=starts_at,
        ends_at=starts_at + timedelta(hours=1),
    )


def dispatched_event_ids(dispatcher: AsyncMock) -> list[EventID]:
    return [call.args[0].args[0] for call in dispatcher.dispatch.call_args_list]


async def make_cache(stack: AsyncExitStack) -> Cache:
    """Build the in-memory cache the app uses between key fetches."""
    return await get_cache(
        state=State(),
        stack=stack,
        settings=Settings(_env_file=None, cache=CacheSettings(url="sqlite:///:memory:")),
    )


async def test_search_key_cache_key_is_scoped_to_the_instance(
    search_settings: SearchSettings,
) -> None:
    cache_key = await _get_search_cache_key(search_settings)

    assert cache_key == "search/http%3A%2F%2Fsearch%3A7700%2F/key"
    # Deployments sharing a cache must not share a key from another instance.
    other_instance = search_settings.model_copy(update={"url": "http://other:7700"})
    assert await _get_search_cache_key(other_instance) != cache_key


async def test_get_search_key_caches_key_for_every_worker(
    search_settings: SearchSettings,
    mock_search_transport: MockSearchTransport,
) -> None:
    requests = mock_search_transport(respond_with_key)
    cache_key = await _get_search_cache_key(search_settings)
    ttl = timedelta(minutes=1)

    async with AsyncExitStack() as stack:
        cache = await make_cache(stack)

        key = await get_search_key(
            cache=cache,
            cache_key=cache_key,
            search=search_settings,
            ttl=ttl,
        )

        assert key == "search-key"
        assert await cache.get(cache_key) == "search-key"
        assert len(requests) == 1

        # A second worker sharing the cache reuses the key instead of fetching it.
        reused = await get_search_key(
            cache=cache,
            cache_key=cache_key,
            search=search_settings,
            ttl=ttl,
        )

        assert reused == "search-key"
        assert len(requests) == 1


async def test_get_search_key_caches_fetch_failures(
    search_settings: SearchSettings,
    mock_search_transport: MockSearchTransport,
    make_traveller: MakeTraveller,
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if len(requests) == 1:
            return httpx2.Response(404, json={"code": "api_key_not_found"})
        return respond_with_key(request)

    requests = mock_search_transport(handler)
    cache_key = await _get_search_cache_key(search_settings)
    traveller = make_traveller(datetime(2024, 1, 1, tzinfo=UTC))
    ttl = timedelta(minutes=1)

    async with AsyncExitStack() as stack:
        cache = await make_cache(stack)

        with pytest.raises(HTTPException) as failed:
            await get_search_key(
                cache=cache,
                cache_key=cache_key,
                search=search_settings,
                ttl=ttl,
            )

        assert failed.value.status_code == 503
        marker = await cache.get(cache_key)
        assert isinstance(marker, str)
        assert marker.startswith("ERROR:")
        assert len(requests) == 1

        # While the marker lives, the failure is answered without probing
        # Meilisearch again.
        with pytest.raises(HTTPException) as cached:
            await get_search_key(
                cache=cache,
                cache_key=cache_key,
                search=search_settings,
                ttl=ttl,
            )

        assert cached.value.status_code == 503
        assert cached.value.detail == "Search is unavailable"
        assert len(requests) == 1

        # Once it expires, the key is fetched again and can recover.
        traveller.shift(timedelta(minutes=2))
        key = await get_search_key(
            cache=cache,
            cache_key=cache_key,
            search=search_settings,
            ttl=ttl,
        )

        assert key == "search-key"
        assert len(requests) == 2


async def test_get_search_key_expires_after_ttl(
    search_settings: SearchSettings,
    mock_search_transport: MockSearchTransport,
    make_traveller: MakeTraveller,
) -> None:
    mock_search_transport(respond_with_key)
    cache_key = await _get_search_cache_key(search_settings)
    traveller = make_traveller(datetime(2024, 1, 1, tzinfo=UTC))

    async with AsyncExitStack() as stack:
        cache = await make_cache(stack)

        await get_search_key(
            cache=cache,
            cache_key=cache_key,
            search=search_settings,
            ttl=timedelta(seconds=1),
        )
        assert await cache.get(cache_key) == "search-key"

        traveller.shift(timedelta(seconds=2))
        assert await cache.get(cache_key) is None


async def test_flush_dispatches_each_event_once(asynctasq_dispatcher: AsyncMock) -> None:
    indexer = SearchIndexer()
    event = make_event(FIRST_EVENT_ID)

    indexer.reindex_event(event)
    indexer.reindex_event(event)
    await indexer.flush()

    assert dispatched_event_ids(asynctasq_dispatcher) == [FIRST_EVENT_ID]


async def test_flush_dispatches_every_event(asynctasq_dispatcher: AsyncMock) -> None:
    indexer = SearchIndexer()

    indexer.reindex_event(make_event(FIRST_EVENT_ID))
    indexer.reindex_event(make_event(SECOND_EVENT_ID))
    await indexer.flush()

    assert dispatched_event_ids(asynctasq_dispatcher) == [FIRST_EVENT_ID, SECOND_EVENT_ID]


async def test_flush_clears_pending_events(asynctasq_dispatcher: AsyncMock) -> None:
    indexer = SearchIndexer()
    indexer.reindex_event(make_event(FIRST_EVENT_ID))

    await indexer.flush()
    await indexer.flush()

    assert dispatched_event_ids(asynctasq_dispatcher) == [FIRST_EVENT_ID]


async def test_flush_logs_dispatch_failures(
    asynctasq_dispatcher: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    asynctasq_dispatcher.dispatch.side_effect = [
        RuntimeError("The queue is down"),
        "task-id-123",
    ]
    indexer = SearchIndexer()
    indexer.reindex_event(make_event(FIRST_EVENT_ID))
    indexer.reindex_event(make_event(SECOND_EVENT_ID))

    with caplog.at_level(logging.ERROR):
        await indexer.flush()

    # A failed dispatch must not stop the remaining events from syncing.
    assert dispatched_event_ids(asynctasq_dispatcher) == [FIRST_EVENT_ID, SECOND_EVENT_ID]
    assert "Failed to dispatch an event sync" in caplog.text
    assert str(FIRST_EVENT_ID) in caplog.text
