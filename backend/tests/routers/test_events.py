"""Tests for event routes."""

import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from asynctasq import FunctionTask
from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from quickticket.models import (
    Currency,
    Event,
    Money,
    Organization,
    OrganizationMember,
    OrganizationMemberPermissions,
    Ticket,
    User,
    Venue,
)
from quickticket.settings import SearchSettings
from tests.dataset import Dataset
from tests.fixtures.assertions import assert_validation_error
from tests.fixtures.auth import AuthController
from tests.fixtures.dataset import DatasetLoader
from tests.fixtures.search import UseSearch
from tests.fixtures.time import isoformat

EVENT_KEYS = frozenset(
    {
        "created_at",
        "description",
        "display_name",
        "ends_at",
        "id",
        "max_attendees",
        "starts_at",
        "category",
        "ticket_price",
        "tickets_sold",
        "venue",
    },
)
"""The keys served by :class:`quickticket.routers.events.EventRead`."""


async def test_get_events(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    await dataset_loader.load()

    response = await client.get("/api/events")
    assert response.status_code == 200
    data = response.json()

    # Should be limited to 10 events per request
    assert len(data["items"]) == min(10, len(dataset_loader.dataset.events))

    assert set(data) == {"items", "next", "total"}
    assert data["next"] is not None
    assert data["total"] == len(dataset_loader.dataset.events)

    ordered = sorted(
        dataset_loader.dataset.events,
        key=lambda event: event.created_at,
        reverse=True,
    )
    returned = ordered[:10]
    assert [event["id"] for event in data["items"]] == [str(event.id) for event in returned]
    ticket_counts = Counter(ticket.event_id for ticket in dataset_loader.dataset.tickets)

    async with make_session.begin() as session:
        for event in data["items"]:
            expected = await session.get(
                Event,
                UUID(event["id"]),
                options=[selectinload(Event.venue).selectinload(Venue.organization)],
            )
            assert expected is not None
            assert event == {
                "id": str(expected.id),
                "created_at": isoformat(expected.created_at),
                "display_name": expected.display_name,
                "description": expected.description,
                "category": expected.category,
                "starts_at": isoformat(expected.starts_at),
                "ends_at": isoformat(expected.ends_at),
                "ticket_price": expected.ticket_price.model_dump(),
                "max_attendees": expected.max_attendees,
                "tickets_sold": ticket_counts[expected.id],
                "venue": {
                    "id": str(expected.venue.id),
                    "created_at": isoformat(expected.venue.created_at),
                    "display_name": expected.venue.display_name,
                    "description": expected.venue.description,
                    "category": expected.venue.category,
                    "location_name": expected.venue.location_name,
                    "location_coords": expected.venue.location_coords
                    and expected.venue.location_coords.model_dump(),
                    "organization": {
                        "id": str(expected.venue.organization.id),
                        "created_at": isoformat(expected.venue.organization.created_at),
                        "display_name": expected.venue.organization.display_name,
                    },
                },
            }


@pytest.mark.parametrize(
    ("organization_id", "expected_ids"),
    [
        (
            # Éclair Events
            UUID("2cbd7222-4fd3-4cef-9500-79746e76da89"),
            [
                UUID("ad1d67bd-d92c-41e8-8494-c943eaaac05a"),
                UUID("df7b2a4c-6647-43b7-88c7-17ddd2a43080"),
            ],
        ),
        (
            # Lopezs Event Planning and Decor
            UUID("8e21c0af-d7a0-4f06-940c-b23728ae59e1"),
            [
                UUID("5a1231e3-8e9a-4e87-9835-6db515975d7c"),
                UUID("ecca0ef6-390c-4b3e-9ec5-d7c307b642c5"),
                UUID("0c1ed79b-e063-45de-bfce-7283f5247bc3"),
                UUID("21afa1a9-a4ed-4d2f-8908-93b743027fec"),
                UUID("0e161235-9c40-45e6-b4cd-022fd852f6e6"),
            ],
        ),
    ],
)
async def test_get_events_filtered_by_organization(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
    organization_id: UUID,
    expected_ids: list[UUID],
) -> None:
    await dataset_loader.load()

    response = await client.get("/api/events", params={"organization_id": str(organization_id)})
    assert response.status_code == 200
    data = response.json()

    assert [event["id"] for event in data["items"]] == [
        str(expected_id) for expected_id in expected_ids
    ]
    assert data["total"] == len(expected_ids)


async def test_get_events_filtered_by_organization_with_no_events(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()

    # Golden Hour Gatherings has venues, but no events
    response = await client.get(
        "/api/events",
        params={"organization_id": "7092b056-4bec-4f3e-aec4-7f7e8f37b13d"},
    )
    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "next": None,
        "total": 0,
    }


async def test_get_events_filtered_by_nonexistent_organization(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()

    response = await client.get(
        "/api/events",
        params={"organization_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "next": None,
        "total": 0,
    }


async def test_get_events_empty_database(client: AsyncClient) -> None:
    response = await client.get("/api/events")
    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "next": None,
        "total": 0,
    }


async def test_get_events_before_matches_nothing(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()

    before = isoformat(datetime(2026, 1, 1, tzinfo=UTC))
    response = await client.get("/api/events", params={"before": before})
    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "next": None,
        "total": 0,
    }


async def test_get_events_before_is_exclusive(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    ordered = sorted(dataset.events, key=lambda event: event.created_at, reverse=True)

    # Excluding the newest event leaves 11 events, of which the first page holds 10.
    response = await client.get("/api/events", params={"before": isoformat(ordered[0].created_at)})
    assert response.status_code == 200
    data = response.json()

    assert [event["id"] for event in data["items"]] == [str(event.id) for event in ordered[1:11]]
    assert data["next"] == isoformat(ordered[10].created_at)
    assert data["total"] == len(dataset.events) - 1


async def test_get_events_before_and_organization_id(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset

    # Lopezs Event Planning and Decor
    organization_id = UUID("8e21c0af-d7a0-4f06-940c-b23728ae59e1")
    venue_organizations = {venue.id: venue.organization_id for venue in dataset.venues}
    organization_events = sorted(
        (
            event
            for event in dataset.events
            if venue_organizations[event.venue_id] == organization_id
        ),
        key=lambda event: event.created_at,
        reverse=True,
    )

    # The organization has five events; the filter excludes the three newest.
    response = await client.get(
        "/api/events",
        params={
            "organization_id": str(organization_id),
            "before": isoformat(organization_events[2].created_at),
        },
    )
    assert response.status_code == 200
    data = response.json()

    assert [event["id"] for event in data["items"]] == [
        str(event.id) for event in organization_events[3:]
    ]
    assert data["next"] is None
    assert data["total"] == 2


async def test_get_event(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset

    event = dataset.events[0]
    assert event.id == UUID("df7b2a4c-6647-43b7-88c7-17ddd2a43080")
    venue = next(v for v in dataset.venues if v.id == event.venue_id)
    assert venue.location_coords is not None
    organization = next(o for o in dataset.organizations if o.id == venue.organization_id)

    response = await client.get(f"/api/events/{event.id}")
    assert response.status_code == 200
    data = response.json()

    assert set(data) == EVENT_KEYS
    assert data["id"] == str(event.id)
    assert datetime.fromisoformat(data["created_at"]) == event.created_at
    assert data["display_name"] == event.display_name
    assert data["description"] == event.description
    assert data["category"] == event.category
    assert datetime.fromisoformat(data["starts_at"]) == event.starts_at
    assert datetime.fromisoformat(data["ends_at"]) == event.ends_at
    assert data["ticket_price"] == event.ticket_price.model_dump()
    assert data["max_attendees"] == event.max_attendees
    assert data["tickets_sold"] == sum(ticket.event_id == event.id for ticket in dataset.tickets)

    assert set(data["venue"]) == {
        "id",
        "created_at",
        "display_name",
        "description",
        "category",
        "location_name",
        "location_coords",
        "organization",
    }
    assert data["venue"]["id"] == str(venue.id)
    assert datetime.fromisoformat(data["venue"]["created_at"]) == venue.created_at
    assert data["venue"]["display_name"] == venue.display_name
    assert data["venue"]["description"] == venue.description
    assert data["venue"]["category"] == venue.category
    assert data["venue"]["location_name"] == venue.location_name
    assert data["venue"]["location_coords"] == venue.location_coords.model_dump()

    assert set(data["venue"]["organization"]) == {"id", "created_at", "display_name"}
    assert data["venue"]["organization"]["id"] == str(organization.id)
    assert (
        datetime.fromisoformat(data["venue"]["organization"]["created_at"])
        == organization.created_at
    )
    assert data["venue"]["organization"]["display_name"] == organization.display_name


async def test_get_event_not_found(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()

    response = await client.get("/api/events/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


async def test_get_event_includes_tickets_sold(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    ticket_counts = Counter(ticket.event_id for ticket in dataset.tickets)

    # Cover events with no tickets, one ticket, and many tickets.
    for event in (dataset.events[0], dataset.events[1], dataset.events[4]):
        response = await client.get(f"/api/events/{event.id}")

        assert response.status_code == 200
        assert response.json()["tickets_sold"] == ticket_counts[event.id]


async def test_get_event_tickets_sold(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    event = dataset_loader.dataset.events[4]
    assert event.id == UUID("0c1ed79b-e063-45de-bfce-7283f5247bc3")

    response = await client.get(f"/api/events/{event.id}/tickets-sold")

    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"tickets_sold"}
    assert data == {"tickets_sold": 9}


async def test_get_event_tickets_sold_no_tickets(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    event = dataset_loader.dataset.events[0]
    assert event.id == UUID("df7b2a4c-6647-43b7-88c7-17ddd2a43080")

    response = await client.get(f"/api/events/{event.id}/tickets-sold")

    assert response.status_code == 200
    assert response.json() == {"tickets_sold": 0}


async def test_get_event_tickets_sold_counts_each_ticket(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = dataset.events[1]
    assert event.id == UUID("ad1d67bd-d92c-41e8-8494-c943eaaac05a")
    holder = next(ticket for ticket in dataset.tickets if ticket.event_id == event.id)

    before = await client.get(f"/api/events/{event.id}/tickets-sold")
    assert before.status_code == 200
    assert before.json() == {"tickets_sold": 1}

    async with make_session.begin() as session:
        session.add(
            Ticket(
                event_id=event.id,
                user_id=holder.user_id,
                paid_cost=Money(amount=0, currency=Currency.CAD),
            ),
        )

    after = await client.get(f"/api/events/{event.id}/tickets-sold")
    assert after.status_code == 200
    assert after.json() == {"tickets_sold": 2}


async def test_get_event_tickets_sold_isolates_events(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    one_ticket_event = dataset.events[1]
    nine_ticket_event = dataset.events[4]
    assert one_ticket_event.id == UUID("ad1d67bd-d92c-41e8-8494-c943eaaac05a")
    assert nine_ticket_event.id == UUID("0c1ed79b-e063-45de-bfce-7283f5247bc3")

    for event, expected in ((one_ticket_event, 1), (nine_ticket_event, 9)):
        response = await client.get(f"/api/events/{event.id}/tickets-sold")
        assert response.status_code == 200
        assert response.json() == {"tickets_sold": expected}


async def test_get_event_tickets_sold_unauthenticated(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    auth.user = None
    event = dataset_loader.dataset.events[4]
    assert event.id == UUID("0c1ed79b-e063-45de-bfce-7283f5247bc3")

    response = await client.get(f"/api/events/{event.id}/tickets-sold")

    assert response.status_code == 200
    assert response.json() == {"tickets_sold": 9}


async def test_get_event_tickets_sold_not_found(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()

    response = await client.get(
        "/api/events/00000000-0000-0000-0000-000000000000/tickets-sold",
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


def _create_event_payload(
    *,
    venue_id: UUID | str = "00000000-0000-0000-0000-000000000000",
    display_name: str = "Test Hockey Tournament",
    description: str = "A mock hockey game, for testing.",
    category: str = "Sports",
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    max_attendees: int = 500,
    ticket_price: dict[str, object] | None = None,
) -> dict[str, object]:
    """Build an event creation payload, defaulting to an otherwise valid body."""
    if starts_at is None:
        starts_at = datetime.now(UTC) + timedelta(days=1)
    if ends_at is None:
        ends_at = starts_at + timedelta(hours=4)
    return {
        "venue_id": str(venue_id),
        "display_name": display_name,
        "description": description,
        "category": category,
        "starts_at": isoformat(starts_at),
        "ends_at": isoformat(ends_at),
        "max_attendees": max_attendees,
        "ticket_price": {"amount": 50, "currency": "CAD"} if ticket_price is None else ticket_price,
    }


def _owned_venue(dataset: Dataset) -> tuple[Venue, User]:
    """Return a seeded venue and the owner of the organization that holds it."""
    event = dataset.events[0]
    venue = next(item for item in dataset.venues if item.id == event.venue_id)
    member = next(
        item
        for item in dataset.organization_members
        if item.organization_id == venue.organization_id
    )
    user = next(item for item in dataset.users if item.id == member.user_id)
    return venue, user


async def _create_owned_venue(
    make_session: async_sessionmaker[AsyncSession],
    user: User,
) -> Venue:
    """Persist a venue owned by ``user`` and return it."""
    async with make_session.begin() as session:
        organization = Organization(display_name="Test Organization")
        member = OrganizationMember(
            organization_id=organization.id,
            user_id=user.id,
            permissions=OrganizationMemberPermissions.OWNER,
        )
        venue = Venue(
            organization_id=organization.id,
            display_name="Test Venue",
            description="A venue for testing.",
            category="Sports",
            location_name="Test Stadium",
        )
        session.add_all([organization, member, venue])
    return venue


async def test_create_event(
    client: AsyncClient,
    auth: AuthController,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    assert auth.user is not None
    user = auth.user
    async with make_session.begin() as session:
        organization = Organization(display_name="Test Organization")
        member = OrganizationMember(
            organization_id=organization.id,
            user_id=user.id,
            permissions=OrganizationMemberPermissions.OWNER,
        )
        venue = Venue(
            organization_id=organization.id,
            display_name="Test Venue",
            description="A venue for testing.",
            category="Sports",
            location_name="Test Stadium",
        )
        session.add_all([organization, member, venue])

    starts_at = datetime.now(UTC) + timedelta(days=1)
    ends_at = starts_at + timedelta(hours=4)
    response = await client.post(
        "/api/events",
        json=_create_event_payload(venue_id=venue.id, starts_at=starts_at, ends_at=ends_at),
    )
    assert response.status_code == 201
    data = response.json()
    assert response.headers.get_list("location") == [f"https://test/api/events/{data['id']}"]

    assert set(data) == EVENT_KEYS
    assert data["id"] is not None
    assert data["created_at"] is not None
    assert data["display_name"] == "Test Hockey Tournament"
    assert data["description"] == "A mock hockey game, for testing."
    assert data["starts_at"] == isoformat(starts_at)
    assert data["ends_at"] == isoformat(ends_at)
    assert data["ticket_price"] == {"amount": 50, "currency": "CAD"}
    assert data["max_attendees"] == 500
    assert data["tickets_sold"] == 0
    assert data["venue"]["id"] == str(venue.id)
    assert data["venue"]["display_name"] == "Test Venue"
    assert data["venue"]["organization"]["display_name"] == "Test Organization"

    assert data["venue"]["description"] == "A venue for testing."
    assert data["venue"]["category"] == "Sports"
    assert data["venue"]["location_name"] == "Test Stadium"
    assert data["venue"]["location_coords"] is None

    async with make_session.begin() as session:
        persisted = await session.get(Event, UUID(data["id"]))
        assert persisted is not None
        assert persisted.id == UUID(data["id"])


def _dispatched_tasks(dispatcher: AsyncMock) -> list[FunctionTask]:
    """Return the task instances the request dispatched to the queue."""
    return [call.args[0] for call in dispatcher.dispatch.call_args_list]


def _task_name(task: FunctionTask) -> str:
    """Return the name of the function a task wraps."""
    return getattr(task.func, "__name__", repr(task.func))


async def test_create_event_dispatches_search_sync(
    client: AsyncClient,
    auth: AuthController,
    make_session: async_sessionmaker[AsyncSession],
    search_settings: SearchSettings,
    use_search: UseSearch,
    asynctasq_dispatcher: AsyncMock,
) -> None:
    assert auth.user is not None
    use_search(search_settings)
    venue = await _create_owned_venue(make_session, auth.user)

    response = await client.post(
        "/api/events",
        json=_create_event_payload(venue_id=venue.id),
    )
    assert response.status_code == 201

    [task] = _dispatched_tasks(asynctasq_dispatcher)
    assert _task_name(task) == "sync_event"
    assert task.args == (UUID(response.json()["id"]),)


async def test_create_event_commits_before_search_sync(
    client: AsyncClient,
    auth: AuthController,
    make_session: async_sessionmaker[AsyncSession],
    search_settings: SearchSettings,
    use_search: UseSearch,
    asynctasq_dispatcher: AsyncMock,
) -> None:
    assert auth.user is not None
    use_search(search_settings)
    venue = await _create_owned_venue(make_session, auth.user)
    committed: list[bool] = []

    async def dispatch(task: FunctionTask) -> str:
        async with make_session() as session:
            committed.append(await session.get(Event, task.args[0]) is not None)
        return "task-id-123"

    asynctasq_dispatcher.dispatch.side_effect = dispatch

    response = await client.post(
        "/api/events",
        json=_create_event_payload(venue_id=venue.id),
    )

    assert response.status_code == 201
    assert committed == [True]


async def test_create_event_rejection_skips_search_sync(
    client: AsyncClient,
    auth: AuthController,
    make_session: async_sessionmaker[AsyncSession],
    search_settings: SearchSettings,
    use_search: UseSearch,
    asynctasq_dispatcher: AsyncMock,
) -> None:
    assert auth.user is not None
    use_search(search_settings)
    async with make_session.begin() as session:
        organization = Organization(display_name="Test Organization")
        member = OrganizationMember(
            organization_id=organization.id,
            user_id=auth.user.id,
            permissions=OrganizationMemberPermissions.OWNER,
        )
        session.add_all([organization, member])

    response = await client.post("/api/events", json=_create_event_payload())
    assert response.status_code == 400
    assert _dispatched_tasks(asynctasq_dispatcher) == []


async def test_create_event_preserves_multiline_description(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    venue, owner = _owned_venue(dataset_loader.dataset)
    auth.user = owner

    response = await client.post(
        "/api/events",
        json=_create_event_payload(
            venue_id=venue.id,
            description="  ## About\n\nDoors at 7.\n\tBring ID.  ",
        ),
    )

    assert response.status_code == 201
    data = response.json()
    assert data["description"] == "## About\n\nDoors at 7.\n\tBring ID."

    fetched = await client.get(f"/api/events/{data['id']}")
    assert fetched.status_code == 200
    assert fetched.json() == data


@pytest.mark.parametrize("line_break", ["\r\n", "\r", "\u2028", "\u2029"])
async def test_create_event_normalizes_description_line_endings(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    line_break: str,
) -> None:
    await dataset_loader.load()
    venue, owner = _owned_venue(dataset_loader.dataset)
    auth.user = owner

    response = await client.post(
        "/api/events",
        json=_create_event_payload(
            venue_id=venue.id,
            description=f"Line one{line_break}Line two",
        ),
    )

    assert response.status_code == 201
    assert response.json()["description"] == "Line one\nLine two"


async def test_create_event_strips_control_characters_from_description(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    venue, owner = _owned_venue(dataset_loader.dataset)
    auth.user = owner

    response = await client.post(
        "/api/events",
        json=_create_event_payload(
            venue_id=venue.id,
            description="Line\x00 one\x1b\n\nLine\ufeff two",
        ),
    )

    assert response.status_code == 201
    assert response.json()["description"] == "Line one\n\nLine two"


@pytest.mark.parametrize("field", ["description", "category"])
async def test_create_event_strips_surrogates(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    field: str,
) -> None:
    await dataset_loader.load()
    venue, owner = _owned_venue(dataset_loader.dataset)
    auth.user = owner

    payload = _create_event_payload(venue_id=venue.id)
    payload[field] = "a\ud800b"
    # httpx refuses to encode lone surrogates, so send the JSON escapes directly.
    response = await client.post(
        "/api/events",
        content=json.dumps(payload).encode(),
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 201
    assert response.json()[field] == "ab"


async def test_create_event_collapses_category_whitespace(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    venue, owner = _owned_venue(dataset_loader.dataset)
    auth.user = owner

    response = await client.post(
        "/api/events",
        json=_create_event_payload(
            venue_id=venue.id,
            category="  Food \u00a0\t\n Truck  ",
        ),
    )

    assert response.status_code == 201
    assert response.json()["category"] == "Food Truck"


async def test_create_event_accepts_whitespace_only_description(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    venue, owner = _owned_venue(dataset_loader.dataset)
    auth.user = owner

    response = await client.post(
        "/api/events",
        json=_create_event_payload(venue_id=venue.id, description="\n\n  \t\n"),
    )

    assert response.status_code == 201
    assert response.json()["description"] == ""


async def test_create_event_no_permissions(
    client: AsyncClient,
    auth: AuthController,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    assert auth.user is not None
    user = auth.user
    async with make_session.begin() as session:
        organization = Organization(display_name="Test Organization")
        member = OrganizationMember(
            organization_id=organization.id,
            user_id=user.id,
            permissions=OrganizationMemberPermissions(0),
        )
        venue = Venue(
            organization_id=organization.id,
            display_name="Test Venue",
            description="A venue for testing.",
            category="Sports",
            location_name="Test Stadium",
        )
        session.add_all([organization, member, venue])

    response = await client.post(
        "/api/events",
        json=_create_event_payload(venue_id=venue.id),
    )
    assert response.status_code == 403
    assert response.json() == {
        "detail": (
            f"Organization member ({organization.id}, {user.id}) missing permissions: OWNER"
        ),
    }


async def test_create_event_no_venue(
    client: AsyncClient,
    auth: AuthController,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    assert auth.user is not None
    user = auth.user
    async with make_session.begin() as session:
        organization = Organization(display_name="Test Organization")
        member = OrganizationMember(
            organization_id=organization.id,
            user_id=user.id,
            permissions=OrganizationMemberPermissions.OWNER,
        )
        session.add_all([organization, member])

    response = await client.post(
        "/api/events",
        json=_create_event_payload(),
    )
    assert response.status_code == 400
    assert response.json() == {"detail": "Venue not found: 00000000-0000-0000-0000-000000000000"}


async def test_create_event_rejects_max_attendees_below_minimum(
    client: AsyncClient,
) -> None:
    response = await client.post(
        "/api/events",
        json=_create_event_payload(max_attendees=-1),
    )
    assert_validation_error(
        response,
        loc=("body", "max_attendees"),
        error_type="greater_than_equal",
        msg_contains="Input should be greater than or equal to 0",
    )


async def test_create_event_rejects_max_attendees_above_maximum(
    client: AsyncClient,
) -> None:
    response = await client.post(
        "/api/events",
        json=_create_event_payload(max_attendees=10001),
    )
    assert_validation_error(
        response,
        loc=("body", "max_attendees"),
        error_type="less_than_equal",
        msg_contains="Input should be less than or equal to 10000",
    )


async def test_create_event_rejects_naive_datetimes(
    client: AsyncClient,
) -> None:
    starts_at = datetime.now() + timedelta(days=1)  # noqa: DTZ005
    response = await client.post(
        "/api/events",
        json=_create_event_payload(starts_at=starts_at, ends_at=starts_at),
    )
    for field in ("starts_at", "ends_at"):
        assert_validation_error(
            response,
            loc=("body", field),
            error_type="timezone_aware",
            msg_contains="Input should have timezone info",
        )


async def test_create_event_rejects_past_datetimes(
    client: AsyncClient,
) -> None:
    starts_at = datetime.now(UTC) - timedelta(days=1)
    response = await client.post(
        "/api/events",
        json=_create_event_payload(starts_at=starts_at),
    )
    for field in ("starts_at", "ends_at"):
        assert_validation_error(
            response,
            loc=("body", field),
            error_type="datetime_future",
            msg_contains="Input should be in the future",
        )


async def test_create_event_rejects_ends_at_before_starts_at(
    client: AsyncClient,
) -> None:
    starts_at = datetime.now(UTC) + timedelta(days=1)
    ends_at = starts_at - timedelta(hours=1)
    response = await client.post(
        "/api/events",
        json=_create_event_payload(starts_at=starts_at, ends_at=ends_at),
    )
    assert_validation_error(
        response,
        loc=("body",),
        error_type="value_error",
        msg_contains="starts_at must be before ends_at",
    )


@pytest.mark.parametrize("offset", [timedelta(), timedelta(minutes=59)])
async def test_create_event_rejects_duration_below_minimum(
    client: AsyncClient,
    offset: timedelta,
) -> None:
    starts_at = datetime.now(UTC) + timedelta(days=1)
    response = await client.post(
        "/api/events",
        json=_create_event_payload(starts_at=starts_at, ends_at=starts_at + offset),
    )
    assert_validation_error(
        response,
        loc=("body",),
        error_type="value_error",
        msg_contains="Event duration must be between 1:00:00 and 7 days, 0:00:00",
    )


async def test_create_event_rejects_duration_above_maximum(
    client: AsyncClient,
) -> None:
    starts_at = datetime.now(UTC) + timedelta(days=1)
    response = await client.post(
        "/api/events",
        json=_create_event_payload(starts_at=starts_at, ends_at=starts_at + timedelta(days=8)),
    )
    assert_validation_error(
        response,
        loc=("body",),
        error_type="value_error",
        msg_contains="Event duration must be between 1:00:00 and 7 days, 0:00:00",
    )


async def test_create_event_rejects_unknown_field(client: AsyncClient) -> None:
    payload = _create_event_payload()
    payload["bogus"] = "x"

    response = await client.post("/api/events", json=payload)

    assert_validation_error(
        response,
        loc=("body", "bogus"),
        error_type="extra_forbidden",
        msg_contains="Extra inputs are not permitted",
    )


async def test_create_event_rejects_unknown_ticket_price_field(client: AsyncClient) -> None:
    payload = _create_event_payload(
        ticket_price={"amount": 50, "currency": "CAD", "bogus": 1},
    )

    response = await client.post("/api/events", json=payload)

    assert_validation_error(
        response,
        loc=("body", "ticket_price", "bogus"),
        error_type="extra_forbidden",
        msg_contains="Extra inputs are not permitted",
    )


async def test_create_event_accepts_zero_ticket_price(
    client: AsyncClient,
    auth: AuthController,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    assert auth.user is not None
    venue = await _create_owned_venue(make_session, auth.user)

    response = await client.post(
        "/api/events",
        json=_create_event_payload(
            venue_id=venue.id,
            ticket_price={"amount": 0, "currency": "CAD"},
        ),
    )

    assert response.status_code == 201
    data = response.json()
    assert data["ticket_price"] == {"amount": 0, "currency": "CAD"}

    async with make_session.begin() as session:
        persisted = await session.get(Event, UUID(data["id"]))
        assert persisted is not None
        assert persisted.ticket_price.model_dump() == {"amount": 0, "currency": "CAD"}


async def test_create_event_rejects_negative_ticket_price(client: AsyncClient) -> None:
    response = await client.post(
        "/api/events",
        json=_create_event_payload(ticket_price={"amount": -1, "currency": "CAD"}),
    )

    assert_validation_error(
        response,
        loc=("body", "ticket_price", "amount"),
        error_type="greater_than_equal",
        msg_contains="greater than or equal to 0",
    )

    events = await client.get("/api/events")
    assert events.status_code == 200
    assert events.json()["total"] == 0


@pytest.mark.parametrize(("amount", "expected"), [("50", 50), (1.0, 1), (True, 1)])
async def test_create_event_accepts_coerced_ticket_price_amounts(
    client: AsyncClient,
    auth: AuthController,
    make_session: async_sessionmaker[AsyncSession],
    amount: object,
    expected: int,
) -> None:
    # Pydantic's lax mode coerces these to an int. Field(strict=True) would reject them.
    assert auth.user is not None
    venue = await _create_owned_venue(make_session, auth.user)

    response = await client.post(
        "/api/events",
        json=_create_event_payload(
            venue_id=venue.id,
            ticket_price={"amount": amount, "currency": "CAD"},
        ),
    )

    assert response.status_code == 201
    assert response.json()["ticket_price"] == {"amount": expected, "currency": "CAD"}


@pytest.mark.parametrize("amount", [1.5, -0.5, None])
async def test_create_event_rejects_malformed_ticket_price_amount(
    client: AsyncClient,
    amount: object,
) -> None:
    response = await client.post(
        "/api/events",
        json=_create_event_payload(ticket_price={"amount": amount, "currency": "CAD"}),
    )

    assert response.status_code == 422
    locations = {tuple(error["loc"]) for error in response.json()["detail"]}
    assert ("body", "ticket_price", "amount") in locations


async def test_edit_event(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    dataset = dataset_loader.dataset

    event = dataset.events[0]
    _make_event_upcoming(event)
    await dataset_loader.load()
    venue = next(item for item in dataset.venues if item.id == event.venue_id)
    organization = next(item for item in dataset.organizations if item.id == venue.organization_id)
    member = next(
        item for item in dataset.organization_members if item.organization_id == organization.id
    )
    auth.user = next(user for user in dataset.users if user.id == member.user_id)

    response = await client.patch(
        f"/api/events/{event.id}",
        json={
            "display_name": "Edited Event",
            "description": "An edited event.",
            "category": "Comedy",
            "max_attendees": 250,
            "ticket_price": {"amount": 2500, "currency": "CAD"},
        },
    )
    assert response.status_code == 200
    data = response.json()

    assert set(data) == EVENT_KEYS
    assert data["id"] == str(event.id)
    assert data["display_name"] == "Edited Event"
    assert data["description"] == "An edited event."
    assert data["category"] == "Comedy"
    assert data["max_attendees"] == 250
    assert data["ticket_price"] == {"amount": 2500, "currency": "CAD"}
    assert data["tickets_sold"] == 0

    # Fields absent from the payload keep their seeded values.
    assert datetime.fromisoformat(data["starts_at"]) == event.starts_at
    assert datetime.fromisoformat(data["ends_at"]) == event.ends_at
    assert data["venue"]["id"] == str(venue.id)

    fetched = await client.get(f"/api/events/{event.id}")
    assert fetched.status_code == 200
    assert fetched.json() == data


async def test_edit_event_dispatches_search_sync(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    search_settings: SearchSettings,
    use_search: UseSearch,
    asynctasq_dispatcher: AsyncMock,
) -> None:
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    _make_event_upcoming(event)
    await dataset_loader.load()
    auth.user = _owner_of_event(dataset, event)
    use_search(search_settings)

    response = await client.patch(
        f"/api/events/{event.id}",
        json={"display_name": "Edited Event"},
    )
    assert response.status_code == 200

    [task] = _dispatched_tasks(asynctasq_dispatcher)
    assert _task_name(task) == "sync_event"
    assert task.args == (event.id,)


async def test_edit_event_not_found(client: AsyncClient) -> None:
    response = await client.patch(
        "/api/events/00000000-0000-0000-0000-000000000000",
        json={"display_name": "Edited Event"},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


def _owner_of_event(dataset: Dataset, event: Event) -> User:
    """Return the owner of the organization that holds the event's venue."""
    venue = next(item for item in dataset.venues if item.id == event.venue_id)
    member = next(
        item
        for item in dataset.organization_members
        if item.organization_id == venue.organization_id
    )
    return next(user for user in dataset.users if user.id == member.user_id)


def _make_event_upcoming(event: Event) -> None:
    """Move the seeded event into the future, before the dataset is loaded."""
    event.starts_at = datetime.now(UTC) + timedelta(days=1)
    event.ends_at = event.starts_at + timedelta(hours=4)


def _make_event_ongoing(event: Event) -> None:
    """Move the seeded event around now, before the dataset is loaded."""
    now = datetime.now(UTC)
    event.starts_at = now - timedelta(hours=1)
    event.ends_at = now + timedelta(hours=1)


async def test_edit_event_dates(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    _make_event_upcoming(event)
    await dataset_loader.load()
    auth.user = _owner_of_event(dataset, event)

    starts_at = datetime.now(UTC) + timedelta(days=2)
    ends_at = starts_at + timedelta(hours=4)
    response = await client.patch(
        f"/api/events/{event.id}",
        json={"starts_at": isoformat(starts_at), "ends_at": isoformat(ends_at)},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["starts_at"] == isoformat(starts_at)
    assert data["ends_at"] == isoformat(ends_at)

    fetched = await client.get(f"/api/events/{event.id}")
    assert fetched.status_code == 200
    assert fetched.json() == data


async def test_edit_event_started_blocks_date_changes(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    _make_event_ongoing(event)
    await dataset_loader.load()
    auth.user = _owner_of_event(dataset, event)

    starts_at = datetime.now(UTC) + timedelta(days=1)
    ends_at = starts_at + timedelta(hours=4)
    response = await client.patch(
        f"/api/events/{event.id}",
        json={"starts_at": isoformat(starts_at), "ends_at": isoformat(ends_at)},
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Event has started and its dates can no longer be changed",
    }


async def test_edit_event_started_allows_other_fields(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    _make_event_ongoing(event)
    await dataset_loader.load()
    auth.user = _owner_of_event(dataset, event)

    response = await client.patch(
        f"/api/events/{event.id}",
        json={"display_name": "Edited Event"},
    )

    assert response.status_code == 200
    assert response.json()["display_name"] == "Edited Event"


async def test_edit_event_ended_is_locked(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    assert event.ends_at < datetime.now(UTC)
    auth.user = _owner_of_event(dataset, event)

    response = await client.patch(
        f"/api/events/{event.id}",
        json={"display_name": "Edited Event"},
    )

    assert response.status_code == 409
    assert response.json() == {"detail": "Event has ended and can no longer be edited"}


async def test_edit_event_unauthenticated(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    auth.user = None

    response = await client.patch(f"/api/events/{event.id}", json={"display_name": "Edited Event"})

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


async def test_edit_event_non_member(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    venue = next(item for item in dataset.venues if item.id == event.venue_id)
    member_ids = {member.user_id for member in dataset.organization_members}
    auth.user = next(user for user in dataset.users if user.id not in member_ids)

    response = await client.patch(f"/api/events/{event.id}", json={"display_name": "Edited Event"})

    assert response.status_code == 403
    assert response.json() == {
        "detail": (
            f"User ({auth.user.id}) is not a member of organization ({venue.organization_id})"
        ),
    }


async def test_edit_event_member_without_owner(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    venue = next(item for item in dataset.venues if item.id == event.venue_id)
    member = next(
        item
        for item in dataset.organization_members
        if item.organization_id == venue.organization_id
    )
    # Downgrade the member before loading so the request authenticates as a
    # member that lacks the OWNER permission.
    member.permissions = OrganizationMemberPermissions(0)
    await dataset_loader.load()
    auth.user = next(user for user in dataset.users if user.id == member.user_id)

    response = await client.patch(f"/api/events/{event.id}", json={"display_name": "Edited Event"})

    assert response.status_code == 403
    assert response.json() == {
        "detail": (
            f"Organization member ({venue.organization_id}, {auth.user.id}) "
            "missing permissions: OWNER"
        ),
    }


async def test_edit_event_cross_organization(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    venue = next(item for item in dataset.venues if item.id == event.venue_id)
    other_member = next(
        member
        for member in dataset.organization_members
        if member.organization_id != venue.organization_id
    )
    auth.user = next(user for user in dataset.users if user.id == other_member.user_id)

    response = await client.patch(f"/api/events/{event.id}", json={"display_name": "Edited Event"})

    assert response.status_code == 403
    assert response.json() == {
        "detail": (
            f"User ({auth.user.id}) is not a member of organization ({venue.organization_id})"
        ),
    }


async def test_edit_event_no_fields(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    _make_event_upcoming(event)
    await dataset_loader.load()
    auth.user = _owner_of_event(dataset, event)

    response = await client.patch(f"/api/events/{event.id}", json={})

    assert response.status_code == 400
    assert response.json() == {"detail": "No fields to update"}


async def test_edit_event_no_fields_on_ended_event(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    """An empty payload is a client error even when the event is locked."""
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    assert event.ends_at < datetime.now(UTC)
    auth.user = _owner_of_event(dataset, event)

    response = await client.patch(f"/api/events/{event.id}", json={})

    assert response.status_code == 400
    assert response.json() == {"detail": "No fields to update"}


@pytest.mark.parametrize("field", ["starts_at", "ends_at"])
async def test_edit_event_requires_both_dates(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    field: str,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    auth.user = _owner_of_event(dataset, event)

    response = await client.patch(
        f"/api/events/{event.id}",
        json={field: isoformat(datetime.now(UTC) + timedelta(days=1))},
    )

    assert_validation_error(
        response,
        loc=("body",),
        error_type="value_error",
        msg_contains="Must set starts_at and ends_at together",
    )


@pytest.mark.parametrize(
    ("starts_delta", "ends_delta", "msg_contains"),
    [
        (timedelta(days=2), timedelta(days=1), "starts_at must be before ends_at"),
        (timedelta(days=1), timedelta(days=1), "Event duration must be between"),
        (timedelta(days=1), timedelta(days=1, minutes=59), "Event duration must be between"),
        (timedelta(days=1), timedelta(days=8, seconds=1), "Event duration must be between"),
    ],
)
async def test_edit_event_rejects_invalid_duration(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    starts_delta: timedelta,
    ends_delta: timedelta,
    msg_contains: str,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    auth.user = _owner_of_event(dataset, event)

    now = datetime.now(UTC)
    response = await client.patch(
        f"/api/events/{event.id}",
        json={
            "starts_at": isoformat(now + starts_delta),
            "ends_at": isoformat(now + ends_delta),
        },
    )

    assert_validation_error(
        response,
        loc=("body",),
        error_type="value_error",
        msg_contains=msg_contains,
    )


async def test_edit_event_rejects_past_datetimes(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    auth.user = _owner_of_event(dataset, event)

    starts_at = datetime.now(UTC) - timedelta(days=1)
    ends_at = starts_at + timedelta(hours=4)
    response = await client.patch(
        f"/api/events/{event.id}",
        json={"starts_at": isoformat(starts_at), "ends_at": isoformat(ends_at)},
    )

    for field in ("starts_at", "ends_at"):
        assert_validation_error(
            response,
            loc=("body", field),
            error_type="datetime_future",
            msg_contains="Input should be in the future",
        )


@pytest.mark.parametrize("duration", [timedelta(hours=1), timedelta(days=7)])
async def test_edit_event_accepts_duration_boundaries(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    duration: timedelta,
) -> None:
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    _make_event_upcoming(event)
    await dataset_loader.load()
    auth.user = _owner_of_event(dataset, event)

    starts_at = datetime.now(UTC) + timedelta(days=2)
    ends_at = starts_at + duration
    response = await client.patch(
        f"/api/events/{event.id}",
        json={"starts_at": isoformat(starts_at), "ends_at": isoformat(ends_at)},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["starts_at"] == isoformat(starts_at)
    assert data["ends_at"] == isoformat(ends_at)


async def test_edit_event_preserves_multiline_description(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    _make_event_upcoming(event)
    await dataset_loader.load()
    auth.user = _owner_of_event(dataset, event)

    response = await client.patch(
        f"/api/events/{event.id}",
        json={"description": "Line one\n\nLine two"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["description"] == "Line one\n\nLine two"

    fetched = await client.get(f"/api/events/{event.id}")
    assert fetched.status_code == 200
    assert fetched.json() == data


@pytest.mark.parametrize("max_attendees", [0, 10000])
async def test_edit_event_accepts_max_attendees_boundaries(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    max_attendees: int,
) -> None:
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    _make_event_upcoming(event)
    await dataset_loader.load()
    auth.user = _owner_of_event(dataset, event)

    response = await client.patch(
        f"/api/events/{event.id}",
        json={"max_attendees": max_attendees},
    )

    assert response.status_code == 200
    assert response.json()["max_attendees"] == max_attendees


@pytest.mark.parametrize("max_attendees", [-1, 10001])
async def test_edit_event_rejects_max_attendees_out_of_range(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    max_attendees: int,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    auth.user = _owner_of_event(dataset, event)

    response = await client.patch(
        f"/api/events/{event.id}",
        json={"max_attendees": max_attendees},
    )

    assert response.status_code == 422
    locations = {tuple(error["loc"]) for error in response.json()["detail"]}
    assert ("body", "max_attendees") in locations


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("display_name", ""),
        ("display_name", "  ab "),
        ("display_name", "x" * 129),
        ("category", "x" * 129),
        ("description", "x" * 4097),
    ],
)
async def test_edit_event_rejects_invalid_fields(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    field: str,
    value: str,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    auth.user = _owner_of_event(dataset, event)

    response = await client.patch(f"/api/events/{event.id}", json={field: value})

    assert response.status_code == 422
    locations = {tuple(error["loc"]) for error in response.json()["detail"]}
    assert ("body", field) in locations


@pytest.mark.parametrize(
    "field",
    ["display_name", "description", "category", "max_attendees", "ticket_price"],
)
async def test_edit_event_rejects_null_fields(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    field: str,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    auth.user = _owner_of_event(dataset, event)

    response = await client.patch(f"/api/events/{event.id}", json={field: None})

    assert response.status_code == 422
    locations = {tuple(error["loc"]) for error in response.json()["detail"]}
    assert ("body", field) in locations


@pytest.mark.parametrize(
    "changes",
    [
        {"bogus": "x"},
        {"display_name": "Changed", "bogus": "x"},
    ],
)
async def test_edit_event_rejects_unknown_field(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    changes: dict[str, object],
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    auth.user = _owner_of_event(dataset, event)

    response = await client.patch(f"/api/events/{event.id}", json=changes)

    assert_validation_error(
        response,
        loc=("body", "bogus"),
        error_type="extra_forbidden",
        msg_contains="Extra inputs are not permitted",
    )

    fetched = await client.get(f"/api/events/{event.id}")
    assert fetched.status_code == 200
    assert fetched.json()["display_name"] == event.display_name


@pytest.mark.parametrize(
    "changes",
    [
        {"ticket_price": {"amount": 50, "currency": "CAD", "bogus": 1}},
        {
            "display_name": "Changed",
            "ticket_price": {"amount": 50, "currency": "CAD", "bogus": 1},
        },
    ],
)
async def test_edit_event_rejects_unknown_ticket_price_field(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    changes: dict[str, object],
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    auth.user = _owner_of_event(dataset, event)

    response = await client.patch(f"/api/events/{event.id}", json=changes)

    assert_validation_error(
        response,
        loc=("body", "ticket_price", "bogus"),
        error_type="extra_forbidden",
        msg_contains="Extra inputs are not permitted",
    )

    fetched = await client.get(f"/api/events/{event.id}")
    assert fetched.status_code == 200
    data = fetched.json()
    assert data["display_name"] == event.display_name
    assert data["ticket_price"] == event.ticket_price.model_dump()


async def test_edit_event_accepts_zero_ticket_price(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    _make_event_upcoming(event)
    await dataset_loader.load()
    auth.user = _owner_of_event(dataset, event)

    priced = await client.patch(
        f"/api/events/{event.id}",
        json={"ticket_price": {"amount": 2500, "currency": "CAD"}},
    )
    assert priced.status_code == 200

    response = await client.patch(
        f"/api/events/{event.id}",
        json={"ticket_price": {"amount": 0, "currency": "CAD"}},
    )

    assert response.status_code == 200
    assert response.json()["ticket_price"] == {"amount": 0, "currency": "CAD"}

    fetched = await client.get(f"/api/events/{event.id}")
    assert fetched.status_code == 200
    assert fetched.json()["ticket_price"] == {"amount": 0, "currency": "CAD"}


async def test_edit_event_rejects_negative_ticket_price(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    _make_event_upcoming(event)
    await dataset_loader.load()
    auth.user = _owner_of_event(dataset, event)

    priced = await client.patch(
        f"/api/events/{event.id}",
        json={"ticket_price": {"amount": 2500, "currency": "CAD"}},
    )
    assert priced.status_code == 200

    response = await client.patch(
        f"/api/events/{event.id}",
        json={"ticket_price": {"amount": -1, "currency": "CAD"}},
    )

    assert_validation_error(
        response,
        loc=("body", "ticket_price", "amount"),
        error_type="greater_than_equal",
        msg_contains="greater than or equal to 0",
    )

    fetched = await client.get(f"/api/events/{event.id}")
    assert fetched.status_code == 200
    assert fetched.json()["ticket_price"] == {"amount": 2500, "currency": "CAD"}


async def test_edit_event_rejects_negative_ticket_price_alongside_valid_changes(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = dataset.events[0]
    auth.user = _owner_of_event(dataset, event)

    response = await client.patch(
        f"/api/events/{event.id}",
        json={
            "display_name": "Changed",
            "ticket_price": {"amount": -1, "currency": "CAD"},
        },
    )

    assert_validation_error(
        response,
        loc=("body", "ticket_price", "amount"),
        error_type="greater_than_equal",
        msg_contains="greater than or equal to 0",
    )

    fetched = await client.get(f"/api/events/{event.id}")
    assert fetched.status_code == 200
    data = fetched.json()
    assert data["display_name"] == event.display_name
    assert data["ticket_price"] == event.ticket_price.model_dump()


async def test_delete_event_not_implemented(client: AsyncClient) -> None:
    response = await client.delete("/api/events/00000000-0000-0000-0000-000000000000")

    assert response.status_code == 501
