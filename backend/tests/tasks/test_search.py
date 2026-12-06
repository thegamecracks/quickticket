"""Tests for the event search sync task.

The task builds documents from the database and writes or deletes them in
Meilisearch, so these tests replace the search backend with a fake to cover
indexing, virtual venues, deletions, and unconfigured search.

"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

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
    SearchIndexError,
    load_event_for_document,
)
from quickticket.search.backends import SearchRejected
from quickticket.settings import SearchSettings
from quickticket.tasks.search import sync_event
from tests.fixtures.dataset import DatasetLoader
from tests.fixtures.search import UseSearch
from tests.search.fakes import FakeSearchBackend, a_provisioned_backend


async def run_sync(event_id: EventID) -> None:
    # Mirrors the worker's InjectableTaskExecutor cleanup.
    async with injectable_scope():
        await sync_event(event_id).run()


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
    fake = use_search(search_settings, a_provisioned_backend())

    await run_sync(event.id)

    # The wire format is pinned in tests/search/test_documents.py; comparing
    # against the shared loader here asserts which document the task sends.
    document = await read_document(make_session, event.id)
    assert fake.calls[0] == ("get_index", EVENTS_INDEX_UID)
    assert fake.calls[1] == ("add_documents", EVENTS_INDEX_UID, [document])
    assert fake.calls[2][:2] == ("wait_for_task", 1)
    assert fake.documents[EVENTS_INDEX_UID] == {document["id"]: document}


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

    fake = use_search(search_settings, a_provisioned_backend())

    await run_sync(event.id)

    [document] = fake.documents[EVENTS_INDEX_UID].values()
    assert "_geo" not in document
    assert document["venue"]["location_coords"] is None
    assert document["organization"]["display_name"] == "Test Organization"
    assert document["ticket_price"] == {"amount": 500, "currency": "CAD"}


async def test_sync_event_deletes_missing_event(
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    event_id = EventID(UUID("00000000-0000-0000-0000-000000000000"))
    fake = use_search(search_settings)

    await run_sync(event_id)

    assert fake.calls[0] == ("delete_document", EVENTS_INDEX_UID, str(event_id))
    assert fake.calls[1][:2] == ("wait_for_task", 1)


async def test_sync_event_ignores_already_deleted_document(
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    class MissingDocumentBackend(FakeSearchBackend):
        """A backend where deleting a document Meilisearch does not have is a no-op."""

        async def delete_document(self, uid: str, document_id: str) -> int | None:
            self.calls.append(("delete_document", uid, document_id))
            return None

    fake = use_search(search_settings, MissingDocumentBackend())

    await run_sync(EventID(UUID("00000000-0000-0000-0000-000000000000")))

    assert [call[0] for call in fake.calls] == ["delete_document"]


async def test_sync_event_skips_unconfigured_search(
    dataset_loader: DatasetLoader,
    use_search: UseSearch,
) -> None:
    await dataset_loader.load()
    event = dataset_loader.dataset.events[0]
    fake = use_search(None)

    await run_sync(event.id)

    assert fake.calls == []


async def test_sync_event_raises_for_rejected_document(
    dataset_loader: DatasetLoader,
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    await dataset_loader.load()
    event = dataset_loader.dataset.events[0]
    fake = use_search(search_settings, a_provisioned_backend())
    fake.fail_next("add_documents", SearchRejected(400, "invalid_document"))

    with pytest.raises(SearchError, match="Failed to index documents"):
        await run_sync(event.id)


async def test_sync_event_refuses_an_unprovisioned_index(
    dataset_loader: DatasetLoader,
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    await dataset_loader.load()
    event = dataset_loader.dataset.events[0]
    fake = use_search(search_settings)

    with pytest.raises(SearchIndexError, match="quickticket search init-indexes"):
        await run_sync(event.id)

    assert [call[0] for call in fake.calls] == ["get_index"]
