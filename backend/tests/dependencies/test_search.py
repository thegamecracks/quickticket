import logging
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

from quickticket.dependencies.search import SearchIndexer
from quickticket.models import Event, EventID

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
