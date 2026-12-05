"""Tests for search dependencies.

Covers the search-key dependency's fetch adapter — the instance-scoped cache
key, the request it sends, and how a failed fetch surfaces — and the
request-scoped indexer's dispatch behavior. The cache-aside policy itself is
covered by ``tests/cache/test_fetch.py``.

"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fastapi import HTTPException

from quickticket.cache import cache_key
from quickticket.dependencies.search import SearchIndexer, get_search_key
from quickticket.models import Event, EventID
from quickticket.search import SEARCH_KEY_UID
from quickticket.settings import SearchSettings
from tests.fixtures.cache import MakeCache
from tests.search.fakes import FakeSearchBackend, a_key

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


async def test_get_search_key_is_scoped_to_the_instance(
    search_settings: SearchSettings,
    mock_search_backend: Callable[[FakeSearchBackend], FakeSearchBackend],
    make_cache: MakeCache,
) -> None:
    fake = mock_search_backend(FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()}))
    cache = await make_cache()

    await get_search_key(cache=cache, search=search_settings)

    # Deployments sharing a cache must not share a key from another instance.
    other_instance = search_settings.model_copy(update={"url": "http://other:7700"})
    await get_search_key(cache=cache, search=other_instance)

    assert len(fake.calls) == 2


async def test_get_search_key_fetches_from_meilisearch(
    search_settings: SearchSettings,
    mock_search_backend: Callable[[FakeSearchBackend], FakeSearchBackend],
    make_cache: MakeCache,
) -> None:
    fake = mock_search_backend(FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()}))
    cache = await make_cache()

    key = await get_search_key(cache=cache, search=search_settings)

    assert key == "search-key"
    assert await cache.get(cache_key("search", str(search_settings.url), "key")) == "search-key"
    assert fake.calls == [("get_key", SEARCH_KEY_UID)]


async def test_get_search_key_reports_unavailable(
    search_settings: SearchSettings,
    mock_search_backend: Callable[[FakeSearchBackend], FakeSearchBackend],
    make_cache: MakeCache,
) -> None:
    mock_search_backend(FakeSearchBackend())
    cache = await make_cache()

    with pytest.raises(HTTPException) as failed:
        await get_search_key(cache=cache, search=search_settings)

    assert failed.value.status_code == 503
    assert failed.value.detail == "Search is unavailable"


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
