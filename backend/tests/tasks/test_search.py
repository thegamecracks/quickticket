"""Tests for the event search sync task.

The task builds documents from the database and writes or deletes them in
Meilisearch, so these tests fake the HTTP transport and cover indexing, virtual
venues, deletions, and unconfigured search.

"""

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx2
import pytest
from fastapi_injectable import injectable_scope
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from quickticket.models import (
    Event,
    EventID,
    Money,
    Organization,
    Venue,
)
from quickticket.search import (
    EVENTS_INDEX_UID,
    EventDocument,
    SearchError,
    load_event_for_document,
)
from quickticket.settings import SearchSettings
from quickticket.tasks.search import sync_event
from tests.fixtures.dataset import DatasetLoader
from tests.fixtures.search import UseSearch
from tests.search.helpers import task_response


async def run_sync(event_id: EventID) -> None:
    # Mirrors the worker's InjectableTaskExecutor cleanup.
    async with injectable_scope():
        await sync_event(event_id).run()


def accept_task(request: httpx2.Request) -> httpx2.Response:
    """Accept a write, and report the task it enqueued as succeeded."""
    if request.method == "GET" and request.url.path == "/tasks/0":
        return httpx2.Response(200, json=task_response(0, "documentAdditionOrUpdate"))
    return httpx2.Response(
        202,
        json={
            "taskUid": 0,
            "indexUid": EVENTS_INDEX_UID,
            "status": "enqueued",
            "type": "documentAdditionOrUpdate",
            "enqueuedAt": "2024-01-01T00:00:00Z",
        },
    )


async def read_document(
    make_session: async_sessionmaker[AsyncSession],
    event_id: EventID,
) -> dict[str, Any]:
    """Build the document the database holds for an event, through the shared loader."""
    async with make_session.begin() as session:
        event = await load_event_for_document(session, event_id)
        assert event is not None
        return EventDocument.from_event(event).to_index_document()


async def test_sync_event_indexes_event(
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    await dataset_loader.load()
    event = dataset_loader.dataset.events[0]
    requests = use_search(search_settings, accept_task)

    await run_sync(event.id)

    assert len(requests) == 2
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == f"http://search:7700/indexes/{EVENTS_INDEX_UID}/documents"
    assert request.headers["Authorization"] == "Bearer SearchMasterAPIKey"
    assert json.loads(request.content) == [await read_document(make_session, event.id)]
    assert requests[1].url.path == "/tasks/0"


async def test_sync_event_omits_geo_for_virtual_venue(
    make_session: async_sessionmaker[AsyncSession],
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    starts_at = datetime.now(UTC) + timedelta(days=1)
    async with make_session.begin() as session:
        organization = Organization(display_name="Test Organization")
        venue = Venue(
            organization_id=organization.id,
            display_name="Virtual Venue",
            description="A venue without coordinates.",
            category="Comedy",
            location_name="Online",
        )
        event = Event(
            venue_id=venue.id,
            display_name="Virtual Event",
            description="An event without a location.",
            category="Comedy",
            starts_at=starts_at,
            ends_at=starts_at + timedelta(hours=2),
            ticket_price=Money(amount=500, currency="CAD"),
            max_attendees=50,
        )
        session.add_all([organization, venue, event])

    requests = use_search(search_settings, accept_task)

    await run_sync(event.id)

    [document] = json.loads(requests[0].content)
    assert "_geo" not in document
    assert document["venue"]["location_coords"] is None
    assert document["organization"]["display_name"] == "Test Organization"
    assert document["ticket_price"] == {"amount": 500, "currency": "CAD"}


async def test_sync_event_deletes_missing_event(
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    event_id = EventID(UUID("00000000-0000-0000-0000-000000000000"))
    requests = use_search(search_settings, accept_task)

    await run_sync(event_id)

    assert len(requests) == 2
    request = requests[0]
    assert request.method == "DELETE"
    assert str(request.url) == (
        f"http://search:7700/indexes/{EVENTS_INDEX_UID}/documents/{event_id}"
    )
    assert request.headers["Authorization"] == "Bearer SearchMasterAPIKey"
    assert requests[1].url.path == "/tasks/0"


async def test_sync_event_ignores_already_deleted_document(
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(404, json={"code": "document_not_found"})

    use_search(search_settings, handler)

    await run_sync(EventID(UUID("00000000-0000-0000-0000-000000000000")))


async def test_sync_event_skips_unconfigured_search(
    dataset_loader: DatasetLoader,
    use_search: UseSearch,
) -> None:
    await dataset_loader.load()
    event = dataset_loader.dataset.events[0]
    requests = use_search(None, accept_task)

    await run_sync(event.id)

    assert requests == []


async def test_sync_event_raises_for_rejected_document(
    dataset_loader: DatasetLoader,
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    await dataset_loader.load()
    event = dataset_loader.dataset.events[0]

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(400, json={"code": "invalid_document"})

    use_search(search_settings, handler)

    with pytest.raises(SearchError, match="Failed to index documents"):
        await run_sync(event.id)
