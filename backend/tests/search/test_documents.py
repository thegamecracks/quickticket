"""Tests for the event search document and the index settings derived from it.

The document is the one declaration of what the ``events`` index stores, so
these tests pin the wire format, the conditional ``_geo`` field, the epoch
conversion, and the invariant that every declared index attribute resolves in
a written document.

"""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from quickticket.models import Event, EventID, Money, Organization, Venue
from quickticket.search import (
    EVENTS_INDEX_SPEC,
    EventDocument,
    load_event_for_document,
    select_events_for_documents,
)
from tests.fixtures.dataset import DatasetLoader


async def load_document(
    session: AsyncSession,
    event_id: EventID,
) -> dict[str, Any]:
    """Build an event's document through the loader the callers use."""
    event = await load_event_for_document(session, event_id)
    assert event is not None
    return EventDocument.from_event(event).to_index_document()


async def test_event_document_serializes_seeded_event(
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    venue = next(item for item in dataset.venues if item.id == event.venue_id)
    organization = next(item for item in dataset.organizations if item.id == venue.organization_id)
    coords = venue.location_coords
    assert coords is not None

    async with make_session.begin() as session:
        document = await load_document(session, event.id)

    assert document == {
        "id": str(event.id),
        "created_at": int(event.created_at.timestamp()),
        "display_name": event.display_name,
        "description": event.description,
        "category": event.category,
        "starts_at": int(event.starts_at.timestamp()),
        "ends_at": int(event.ends_at.timestamp()),
        "ticket_price": {
            "amount": event.ticket_price.amount,
            "currency": event.ticket_price.currency.value,
        },
        "max_attendees": event.max_attendees,
        "venue": {
            "id": str(venue.id),
            "display_name": venue.display_name,
            "category": venue.category,
            "location_name": venue.location_name,
            "location_coords": coords.model_dump(),
        },
        "organization": {
            "id": str(organization.id),
            "display_name": organization.display_name,
        },
        "_geo": coords.model_dump(),
    }


async def test_event_document_omits_geo_without_coordinates(
    make_session: async_sessionmaker[AsyncSession],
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

    async with make_session.begin() as session:
        document = await load_document(session, event.id)

    assert "_geo" not in document
    assert document["venue"]["location_coords"] is None
    assert document["ticket_price"] == {"amount": 500, "currency": "CAD"}


async def test_event_document_round_trips_through_validation(
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    await dataset_loader.load()
    event = dataset_loader.dataset.events[0]

    async with make_session.begin() as session:
        document = await load_document(session, event.id)

    # The document rejects undeclared attributes, so this fails if a written
    # field is missing from the declaration or vice versa.
    assert EventDocument.model_validate(document).to_index_document() == document


def test_event_document_rejects_undeclared_attributes() -> None:
    document = EventDocument.model_validate(
        {
            "id": "event-1",
            "created_at": 0,
            "display_name": "Event",
            "description": "",
            "category": "",
            "starts_at": 0,
            "ends_at": 0,
            "ticket_price": {"amount": 0, "currency": "CAD"},
            "max_attendees": 0,
            "venue": {
                "id": "venue-1",
                "display_name": "Venue",
                "category": "",
                "location_name": "",
            },
            "organization": {"id": "organization-1", "display_name": "Organization"},
        },
    )

    with pytest.raises(ValidationError):
        EventDocument.model_validate({**document.to_index_document(), "undeclared": True})


async def test_index_spec_attributes_resolve_in_document(
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    await dataset_loader.load()
    event = dataset_loader.dataset.events[0]

    async with make_session.begin() as session:
        document = await load_document(session, event.id)

    settings = EVENTS_INDEX_SPEC.settings
    assert "venue.location_name" in (settings.filterable_attributes or [])
    paths = [
        *(settings.searchable_attributes or []),
        *(settings.filterable_attributes or []),
        *(settings.sortable_attributes or []),
    ]
    assert paths
    for path in paths:
        assert isinstance(path, str)
        value: Any = document
        for part in path.split("."):
            assert isinstance(value, dict)
            assert part in value, f"{path!r} is missing from the document"
            value = value[part]


async def test_index_spec_primary_key_identifies_document(
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    await dataset_loader.load()
    event = dataset_loader.dataset.events[0]

    async with make_session.begin() as session:
        document = await load_document(session, event.id)

    assert document[EVENTS_INDEX_SPEC.primary_key] == str(event.id)


async def test_select_events_for_documents_loads_relationships(
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    await dataset_loader.load()

    async with make_session.begin() as session:
        events = (await session.scalars(select_events_for_documents())).all()

        # Building a document reads the venue and organization relationships,
        # which raises MissingGreenlet if the statement does not load them
        # eagerly, so constructing one for every event is the assertion.
        assert events
        for event in events:
            EventDocument.from_event(event)
