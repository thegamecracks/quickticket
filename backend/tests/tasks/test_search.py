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
from quickticket.search import EVENTS_INDEX_UID, SearchError
from quickticket.settings import SearchSettings
from quickticket.tasks.search import sync_event
from tests.conftest import DatasetLoader, UseSearch
from tests.dataset import Dataset


async def run_sync(event_id: EventID) -> None:
    # Mirrors the worker's InjectableTaskExecutor cleanup.
    async with injectable_scope():
        await sync_event(event_id).run()


def accept_task(request: httpx2.Request) -> httpx2.Response:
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


def expected_document(dataset: Dataset, event: Event) -> dict[str, Any]:
    """Build the document expected for a seeded event from its rows."""
    venue = next(item for item in dataset.venues if item.id == event.venue_id)
    organization = next(item for item in dataset.organizations if item.id == venue.organization_id)
    coords = venue.location_coords

    document: dict[str, Any] = {
        "id": str(event.id),
        "created_at": int(event.created_at.timestamp()),
        "display_name": event.display_name,
        "description": event.description,
        "category": event.category,
        "starts_at": int(event.starts_at.timestamp()),
        "ends_at": int(event.ends_at.timestamp()),
        "ticket_price": event.ticket_price.model_dump(mode="json"),
        "max_attendees": event.max_attendees,
        "venue": {
            "id": str(venue.id),
            "display_name": venue.display_name,
            "category": venue.category,
            "location_name": venue.location_name,
            "location_coords": coords.model_dump() if coords is not None else None,
        },
        "organization": {
            "id": str(organization.id),
            "display_name": organization.display_name,
        },
    }
    if coords is not None:
        document["_geo"] = coords.model_dump()
    return document


async def test_sync_event_indexes_event(
    dataset_loader: DatasetLoader,
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    await dataset_loader.load()
    event = dataset_loader.dataset.events[0]
    requests = use_search(search_settings, accept_task)

    await run_sync(event.id)

    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == f"http://search:7700/indexes/{EVENTS_INDEX_UID}/documents"
    assert request.headers["Authorization"] == "Bearer SearchMasterAPIKey"
    assert json.loads(request.content) == [
        expected_document(dataset_loader.dataset, event),
    ]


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

    assert len(requests) == 1
    request = requests[0]
    assert request.method == "DELETE"
    assert str(request.url) == (
        f"http://search:7700/indexes/{EVENTS_INDEX_UID}/documents/{event_id}"
    )
    assert request.headers["Authorization"] == "Bearer SearchMasterAPIKey"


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

    with pytest.raises(SearchError, match="Failed to index event"):
        await run_sync(event.id)
