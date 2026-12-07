"""Tests for ticket routes."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
import time_machine
from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm.attributes import set_committed_value

from quickticket.dependencies.models import OrganizationController
from quickticket.models import (
    Currency,
    Money,
    OrganizationID,
    OrganizationMemberPermissions,
    Ticket,
    User,
)
from quickticket.routers import tickets as tickets_router
from tests.dataset import Dataset
from tests.fixtures.assertions import assert_keyset_walk, assert_validation_error
from tests.fixtures.auth import AuthController
from tests.fixtures.dataset import DatasetLoader
from tests.fixtures.time import isoformat

TICKET_KEYS = frozenset({"checked_in_at", "created_at", "event", "id", "paid_cost", "user"})
"""The keys served by :class:`quickticket.routers.tickets.TicketRead`."""

EVENT_KEYS = frozenset({"category", "display_name", "ends_at", "id", "starts_at", "venue"})
"""The keys served by :class:`quickticket.routers.tickets.PartialEvent`."""

NONEXISTENT_ID = UUID("00000000-0000-0000-0000-000000000000")

# Seeded IDs used by the filter tests.
USER_ID = UUID("685cb5b2-2a60-4951-840a-114e6db46905")  # holds 3 tickets
EVENT_ID = UUID("0c1ed79b-e063-45de-bfce-7283f5247bc3")  # holds 9 tickets
FULL_EVENT_ID = UUID("ecca0ef6-390c-4b3e-9ec5-d7c307b642c5")  # holds 10 tickets
VENUE_ID = UUID("d60f59fc-721d-42bb-8a35-821de7cdc7d8")  # holds 16 tickets
ORGANIZATION_ID = UUID("8e21c0af-d7a0-4f06-940c-b23728ae59e1")  # holds 30 tickets
ORG_OWNER_ID = UUID("0daec970-3840-4aad-b2fb-05c1e4fa635d")  # owns ORGANIZATION_ID
OTHER_ORGANIZATION_ID = UUID("dbdf610b-3e5e-4565-b12a-707eb57b8b35")  # ORG_OWNER_ID holds a ticket
OTHER_EVENT_ID = UUID("8f691e68-a0b5-452e-9e27-4b0161dcc62a")  # holds 10 tickets
OTHER_VENUE_ID = UUID("bc96927a-7495-415f-965a-ca00ffda7fc0")  # holds 10 tickets
OTHER_USER_ID = UUID("aba1901e-ae2e-4515-9402-b25b84dcb482")  # holds tickets in several orgs
CALEB_ID = UUID("cf43748d-f2fa-4763-8d7a-82c93b45c23f")  # holds tickets in several orgs
DOWNGRADED_MEMBER_ID = UUID("7ca2be93-1698-419a-9d8e-066dc81deb7c")
DOWNGRADED_ORGANIZATION_ID = UUID("f729f07d-833d-48e3-97e3-61d360b18e2e")

CHECK_IN_TIME = datetime(2026, 10, 17, 12, tzinfo=UTC)
"""A time during :data:`EVENT_ID`, which runs from Oct 17 to Oct 18, 2026."""


def ordered_tickets(dataset: Dataset) -> list[Ticket]:
    """Return the dataset tickets ordered by creation time, newest first."""
    return sorted(dataset.tickets, key=lambda ticket: ticket.created_at, reverse=True)


def filtered_tickets(
    dataset: Dataset,
    *,
    user_id: UUID | None = None,
    event_id: UUID | None = None,
    venue_id: UUID | None = None,
    organization_id: UUID | None = None,
) -> list[Ticket]:
    """Return the dataset tickets matching the given filters, newest first."""
    events = {event.id: event for event in dataset.events}
    venues = {venue.id: venue for venue in dataset.venues}
    matching = []
    for ticket in ordered_tickets(dataset):
        event = events[ticket.event_id]
        venue = venues[event.venue_id]
        if user_id is not None and ticket.user_id != user_id:
            continue
        if event_id is not None and ticket.event_id != event_id:
            continue
        if venue_id is not None and venue.id != venue_id:
            continue
        if organization_id is not None and venue.organization_id != organization_id:
            continue
        matching.append(ticket)
    return matching


def event_payload(dataset: Dataset, ticket: Ticket) -> dict[str, Any]:
    """Build the payload :class:`PartialEvent` serves for ``ticket``'s event."""
    event = next(event for event in dataset.events if event.id == ticket.event_id)
    return {
        "id": str(event.id),
        "display_name": event.display_name,
        "category": event.category,
        "starts_at": isoformat(event.starts_at),
        "ends_at": isoformat(event.ends_at),
        "venue": {"id": str(event.venue_id)},
    }


def ticket_payload(dataset: Dataset, ticket: Ticket) -> dict[str, Any]:
    """Build the payload :class:`TicketRead` serves for ``ticket``."""
    return {
        "id": str(ticket.id),
        "paid_cost": ticket.paid_cost.model_dump(),
        "created_at": isoformat(ticket.created_at),
        "checked_in_at": (
            None if ticket.checked_in_at is None else isoformat(ticket.checked_in_at)
        ),
        "event": event_payload(dataset, ticket),
        "user": {"id": str(ticket.user_id)},
    }


def attendee(dataset: Dataset) -> User:
    """Return the attendee whose tickets the visibility tests expect."""
    return next(user for user in dataset.users if user.id == USER_ID)


def organization_owner(dataset: Dataset) -> User:
    """Return the owner of :data:`ORGANIZATION_ID` used by the visibility tests."""
    return next(user for user in dataset.users if user.id == ORG_OWNER_ID)


def ticket_organization(dataset: Dataset, ticket: Ticket) -> UUID:
    """Return the organization that hosts the event ``ticket`` belongs to."""
    venues = {venue.id: venue for venue in dataset.venues}
    events = {event.id: event for event in dataset.events}
    return venues[events[ticket.event_id].venue_id].organization_id


def assert_page(data: dict[str, Any], expected: Sequence[Ticket]) -> None:
    """Assert one page of the list endpoint against the expected tickets."""
    page = list(expected[:10])
    assert [item["id"] for item in data["items"]] == [str(ticket.id) for ticket in page]
    # A full page continues at its last key; a partial page is the last page.
    next_key = isoformat(page[-1].created_at) if len(page) == 10 else None
    assert data["next"] == next_key
    assert data["total"] == len(expected)


def ticket_to_check_in(dataset: Dataset) -> Ticket:
    """Return a ticket for the check-in tests, held by someone other than the owner."""
    return next(
        ticket
        for ticket in dataset.tickets
        if ticket.event_id == EVENT_ID and ticket.user_id != ORG_OWNER_ID
    )


async def test_get_tickets(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = attendee(dataset)
    ordered = filtered_tickets(dataset, user_id=USER_ID)

    response = await client.get("/api/tickets", params={"user_id": str(USER_ID)})
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    data = response.json()

    assert set(data) == {"items", "next", "total"}
    assert_page(data, ordered)
    for item, ticket in zip(data["items"], ordered[:10], strict=True):
        assert set(item) == TICKET_KEYS
        assert item == ticket_payload(dataset, ticket)


async def test_get_tickets_attendee_sees_only_own_tickets(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = attendee(dataset)
    expected = filtered_tickets(dataset, user_id=USER_ID, organization_id=ORGANIZATION_ID)
    assert len(expected) == 3

    response = await client.get(
        "/api/tickets",
        params={"organization_id": str(ORGANIZATION_ID)},
    )
    assert response.status_code == 200

    assert_page(response.json(), expected)


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"after": "2026-10-20T00:00:00Z"},
        {"before": "2026-10-20T00:00:00Z"},
        {"after": "2026-10-19T00:00:00Z", "before": "2026-10-20T00:00:00Z"},
        {"limit": "5"},
        {"next": "2026-10-20T00:00:00Z"},
    ],
    ids=["none", "after", "before", "time-range", "limit", "next"],
)
async def test_get_tickets_requires_an_entity_filter(
    client: AsyncClient,
    params: dict[str, str],
) -> None:
    response = await client.get("/api/tickets", params=params)

    assert response.status_code == 400
    assert response.json() == {"detail": "Must supply at least one filter"}


async def test_get_tickets_unauthenticated(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    auth.user = None

    response = await client.get(
        "/api/tickets",
        params={"organization_id": str(ORGANIZATION_ID)},
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


async def test_get_tickets_empty_database(client: AsyncClient) -> None:
    response = await client.get("/api/tickets", params={"event_id": str(NONEXISTENT_ID)})
    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "next": None,
        "total": 0,
    }


async def test_get_tickets_org_owner_sees_all_org_tickets(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = organization_owner(dataset)
    expected = filtered_tickets(dataset, organization_id=ORGANIZATION_ID)
    assert len(expected) == 30

    response = await client.get(
        "/api/tickets",
        params={"organization_id": str(ORGANIZATION_ID)},
    )
    assert response.status_code == 200

    assert_page(response.json(), expected)


async def test_get_tickets_org_owner_sees_own_tickets_in_other_orgs(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = organization_owner(dataset)
    expected = filtered_tickets(
        dataset,
        user_id=ORG_OWNER_ID,
        organization_id=OTHER_ORGANIZATION_ID,
    )
    assert len(expected) == 1

    response = await client.get(
        "/api/tickets",
        params={"organization_id": str(OTHER_ORGANIZATION_ID)},
    )
    assert response.status_code == 200

    assert_page(response.json(), expected)


async def test_get_tickets_org_owner_pagination_walk(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = organization_owner(dataset)
    expected = filtered_tickets(dataset, organization_id=ORGANIZATION_ID)

    await assert_keyset_walk(
        client,
        "/api/tickets",
        expected_ids=[ticket.id for ticket in expected],
        limit=10,
        params={"organization_id": str(ORGANIZATION_ID)},
    )


async def test_get_tickets_org_owner_event_pagination_walk(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = organization_owner(dataset)
    expected = filtered_tickets(dataset, event_id=FULL_EVENT_ID)
    assert len(expected) == 10

    # The event's ten tickets span four pages of three.
    await assert_keyset_walk(
        client,
        "/api/tickets",
        expected_ids=[ticket.id for ticket in expected],
        limit=3,
        params={"event_id": str(FULL_EVENT_ID)},
    )


async def test_get_tickets_member_without_owner_sees_only_own_tickets(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    dataset = dataset_loader.dataset
    member = next(
        member
        for member in dataset.organization_members
        if member.organization_id == DOWNGRADED_ORGANIZATION_ID
        and member.user_id == DOWNGRADED_MEMBER_ID
    )
    member.permissions = OrganizationMemberPermissions(0)
    await dataset_loader.load()
    auth.user = next(user for user in dataset.users if user.id == DOWNGRADED_MEMBER_ID)
    expected = filtered_tickets(
        dataset,
        user_id=DOWNGRADED_MEMBER_ID,
        organization_id=DOWNGRADED_ORGANIZATION_ID,
    )
    assert len(expected) == 1

    response = await client.get(
        "/api/tickets",
        params={"organization_id": str(DOWNGRADED_ORGANIZATION_ID)},
    )
    assert response.status_code == 200

    assert_page(response.json(), expected)


async def test_get_tickets_attendee_cannot_filter_by_another_user(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = attendee(dataset)

    response = await client.get("/api/tickets", params={"user_id": str(OTHER_USER_ID)})
    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "next": None,
        "total": 0,
    }


async def test_get_tickets_org_owner_filter_by_user_stays_in_their_orgs(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = organization_owner(dataset)
    expected = filtered_tickets(
        dataset,
        user_id=OTHER_USER_ID,
        organization_id=ORGANIZATION_ID,
    )
    assert len(expected) == 2

    response = await client.get("/api/tickets", params={"user_id": str(OTHER_USER_ID)})
    assert response.status_code == 200

    assert_page(response.json(), expected)


async def test_get_tickets_org_owner_cannot_see_foreign_event_tickets(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = organization_owner(dataset)
    expected = filtered_tickets(dataset, event_id=OTHER_EVENT_ID, user_id=ORG_OWNER_ID)
    assert len(expected) == 1

    response = await client.get("/api/tickets", params={"event_id": str(OTHER_EVENT_ID)})
    assert response.status_code == 200

    assert_page(response.json(), expected)


async def test_get_tickets_org_owner_cannot_see_foreign_venue_tickets(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = organization_owner(dataset)
    expected = filtered_tickets(dataset, venue_id=OTHER_VENUE_ID, user_id=ORG_OWNER_ID)
    assert len(expected) == 1

    response = await client.get("/api/tickets", params={"venue_id": str(OTHER_VENUE_ID)})
    assert response.status_code == 200

    assert_page(response.json(), expected)


async def test_get_tickets_attendee_filter_by_foreign_org_stays_own(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = next(user for user in dataset.users if user.id == CALEB_ID)
    expected = filtered_tickets(
        dataset,
        user_id=CALEB_ID,
        organization_id=OTHER_ORGANIZATION_ID,
    )
    assert len(expected) == 1

    response = await client.get(
        "/api/tickets",
        params={"organization_id": str(OTHER_ORGANIZATION_ID)},
    )
    assert response.status_code == 200

    assert_page(response.json(), expected)


async def test_get_tickets_pagination_walk(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = attendee(dataset)
    expected = filtered_tickets(dataset, user_id=USER_ID)

    await assert_keyset_walk(
        client,
        "/api/tickets",
        expected_ids=[ticket.id for ticket in expected],
        limit=1,
        params={"user_id": str(USER_ID)},
    )


async def test_get_tickets_filtered_pagination_walk(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = attendee(dataset)
    expected = filtered_tickets(dataset, user_id=USER_ID)
    assert len(expected) == 3

    # The attendee's three tickets span four pages of one.
    await assert_keyset_walk(
        client,
        "/api/tickets",
        expected_ids=[ticket.id for ticket in expected],
        limit=1,
        params={"user_id": str(USER_ID)},
    )


async def test_get_tickets_after_is_exclusive(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = attendee(dataset)
    ordered = filtered_tickets(dataset, user_id=USER_ID)

    # The boundary ticket is excluded, leaving the newest ticket.
    response = await client.get(
        "/api/tickets",
        params={
            "user_id": str(USER_ID),
            "after": isoformat(ordered[1].created_at),
        },
    )
    assert response.status_code == 200
    data = response.json()

    assert [item["id"] for item in data["items"]] == [str(ticket.id) for ticket in ordered[:1]]
    assert str(ordered[1].id) not in {item["id"] for item in data["items"]}
    assert data["next"] is None
    assert data["total"] == 1


async def test_get_tickets_before_is_exclusive(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = attendee(dataset)
    ordered = filtered_tickets(dataset, user_id=USER_ID)

    # The boundary ticket is excluded, leaving the oldest ticket.
    response = await client.get(
        "/api/tickets",
        params={
            "user_id": str(USER_ID),
            "before": isoformat(ordered[-2].created_at),
        },
    )
    assert response.status_code == 200
    data = response.json()

    assert [item["id"] for item in data["items"]] == [str(ticket.id) for ticket in ordered[-1:]]
    assert str(ordered[-2].id) not in {item["id"] for item in data["items"]}
    assert data["next"] is None
    assert data["total"] == 1


@pytest.mark.parametrize(
    ("params", "expected_loc", "expected_type", "expected_msg"),
    [
        (
            {"after": "2026-10-20T00:00:00Z", "before": "2026-10-19T00:00:00Z"},
            ("query",),
            "value_error",
            "after must be before before",
        ),
        (
            {"limit": "11"},
            ("query", "limit"),
            "less_than_equal",
            "Input should be less than or equal to 10",
        ),
        (
            {"next": "2026-10-20T00:00:00"},
            ("query", "next"),
            "timezone_aware",
            "Input should have timezone info",
        ),
    ],
)
async def test_get_tickets_rejects_invalid_page_params(
    client: AsyncClient,
    params: dict[str, str],
    expected_loc: tuple[str, ...],
    expected_type: str,
    expected_msg: str,
) -> None:
    response = await client.get("/api/tickets", params=params)

    assert_validation_error(
        response,
        loc=expected_loc,
        error_type=expected_type,
        msg_contains=expected_msg,
    )


@pytest.mark.parametrize(
    "filters",
    [
        {"user_id": USER_ID},
        {"event_id": EVENT_ID},
        {"venue_id": VENUE_ID},
        {"organization_id": ORGANIZATION_ID},
    ],
    ids=["user", "event", "venue", "organization"],
)
async def test_get_tickets_filtered(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    filters: dict[str, UUID],
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = attendee(dataset)
    expected = filtered_tickets(dataset, **{"user_id": USER_ID, **filters})
    assert expected

    response = await client.get(
        "/api/tickets",
        params={name: str(value) for name, value in filters.items()},
    )
    assert response.status_code == 200

    assert_page(response.json(), expected)


@pytest.mark.parametrize(
    "filters",
    [
        # The venue and organization filters join the same paths twice.
        {"venue_id": VENUE_ID, "organization_id": ORGANIZATION_ID},
        {"event_id": EVENT_ID, "user_id": USER_ID},
    ],
    ids=["venue+organization", "event+user"],
)
async def test_get_tickets_filtered_by_multiple(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    filters: dict[str, UUID],
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = attendee(dataset)
    expected = filtered_tickets(dataset, **{"user_id": USER_ID, **filters})
    assert expected

    response = await client.get(
        "/api/tickets",
        params={name: str(value) for name, value in filters.items()},
    )
    assert response.status_code == 200

    assert_page(response.json(), expected)


@pytest.mark.parametrize("filter_name", ["user_id", "event_id", "venue_id", "organization_id"])
async def test_get_tickets_filtered_by_nonexistent(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
    filter_name: str,
) -> None:
    await dataset_loader.load()

    response = await client.get("/api/tickets", params={filter_name: str(NONEXISTENT_ID)})
    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "next": None,
        "total": 0,
    }


@pytest.mark.parametrize("filter_name", ["user_id", "event_id", "venue_id", "organization_id"])
async def test_get_tickets_rejects_malformed_filter_ids(
    client: AsyncClient,
    filter_name: str,
) -> None:
    response = await client.get("/api/tickets", params={filter_name: "nope"})

    assert_validation_error(
        response,
        loc=("query", filter_name),
        error_type="uuid_parsing",
        msg_contains="Input should be a valid UUID",
    )


async def test_get_tickets_serves_paid_cost_not_ticket_price(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = next(event for event in dataset.events if event.id == EVENT_ID)
    user = next(user for user in dataset.users if user.id == USER_ID)
    auth.user = user

    # The event's ticket price is free, so a discounted paid cost distinguishes
    # the ticket's own price from its event's.
    ticket = Ticket(
        event_id=event.id,
        user_id=user.id,
        paid_cost=Money(amount=1500, currency=Currency.CAD),
        created_at=event.starts_at + timedelta(hours=1),
    )
    async with make_session.begin() as session:
        session.add(ticket)

    response = await client.get(f"/api/tickets/{ticket.id}")
    assert response.status_code == 200
    data = response.json()

    assert data["paid_cost"] == {"amount": 1500, "currency": "CAD"}
    assert data["paid_cost"] != event.ticket_price.model_dump()

    listed = await client.get("/api/tickets", params={"event_id": str(event.id)})
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert next(item for item in items if item["id"] == str(ticket.id)) == data


async def test_get_ticket_unauthenticated(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    auth.user = None
    ticket = dataset_loader.dataset.tickets[0]

    response = await client.get(f"/api/tickets/{ticket.id}")

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


async def test_get_ticket_attendee_sees_own_ticket(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = attendee(dataset)
    ticket = next(ticket for ticket in dataset.tickets if ticket.user_id == USER_ID)

    response = await client.get(f"/api/tickets/{ticket.id}")
    assert response.status_code == 200

    assert response.json() == ticket_payload(dataset, ticket)


async def test_get_ticket_hides_another_users_ticket(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = attendee(dataset)
    own = next(ticket for ticket in dataset.tickets if ticket.user_id == USER_ID)
    other = next(
        ticket
        for ticket in dataset.tickets
        if ticket.event_id == own.event_id and ticket.user_id != USER_ID
    )

    response = await client.get(f"/api/tickets/{other.id}")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


async def test_get_ticket_org_owner_sees_org_ticket(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = organization_owner(dataset)
    ticket = next(
        ticket
        for ticket in dataset.tickets
        if ticket_organization(dataset, ticket) == ORGANIZATION_ID
        and ticket.user_id != ORG_OWNER_ID
    )

    response = await client.get(f"/api/tickets/{ticket.id}")
    assert response.status_code == 200

    assert response.json() == ticket_payload(dataset, ticket)


async def test_get_ticket_org_owner_sees_own_ticket_in_other_org(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = organization_owner(dataset)
    ticket = next(ticket for ticket in dataset.tickets if ticket.user_id == ORG_OWNER_ID)
    assert ticket_organization(dataset, ticket) == OTHER_ORGANIZATION_ID

    response = await client.get(f"/api/tickets/{ticket.id}")
    assert response.status_code == 200

    assert response.json() == ticket_payload(dataset, ticket)


async def test_get_ticket_org_owner_cannot_see_foreign_ticket(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = organization_owner(dataset)
    ticket = next(
        ticket
        for ticket in dataset.tickets
        if ticket_organization(dataset, ticket) == OTHER_ORGANIZATION_ID
        and ticket.user_id != ORG_OWNER_ID
    )

    response = await client.get(f"/api/tickets/{ticket.id}")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


async def test_get_ticket_member_without_owner_cannot_see_org_ticket(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    dataset = dataset_loader.dataset
    member = next(
        member
        for member in dataset.organization_members
        if member.organization_id == DOWNGRADED_ORGANIZATION_ID
        and member.user_id == DOWNGRADED_MEMBER_ID
    )
    member.permissions = OrganizationMemberPermissions(0)
    await dataset_loader.load()
    auth.user = next(user for user in dataset.users if user.id == DOWNGRADED_MEMBER_ID)
    ticket = next(
        ticket
        for ticket in dataset.tickets
        if ticket_organization(dataset, ticket) == DOWNGRADED_ORGANIZATION_ID
        and ticket.user_id != DOWNGRADED_MEMBER_ID
    )

    response = await client.get(f"/api/tickets/{ticket.id}")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


async def test_get_ticket(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset

    # This ticket's event has no other seeded tickets.
    ticket = dataset.tickets[0]
    auth.user = next(user for user in dataset.users if user.id == ticket.user_id)
    response = await client.get(f"/api/tickets/{ticket.id}")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    data = response.json()

    assert set(data) == TICKET_KEYS
    assert set(data["event"]) == EVENT_KEYS
    assert set(data["event"]["venue"]) == {"id"}
    assert set(data["user"]) == {"id"}
    assert data == ticket_payload(dataset, ticket)

    listed = await client.get("/api/tickets", params={"event_id": str(ticket.event_id)})
    assert listed.status_code == 200
    assert listed.json()["items"] == [data]


async def test_get_ticket_not_found(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()

    response = await client.get(f"/api/tickets/{NONEXISTENT_ID}")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


async def test_get_ticket_rejects_malformed_id(client: AsyncClient) -> None:
    response = await client.get("/api/tickets/nope")

    assert_validation_error(
        response,
        loc=("path", "ticket_id"),
        error_type="uuid_parsing",
        msg_contains="Input should be a valid UUID",
    )


@time_machine.travel(CHECK_IN_TIME, tick=False)
async def test_check_in_ticket(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = organization_owner(dataset)
    ticket = ticket_to_check_in(dataset)

    response = await client.post(f"/api/tickets/{ticket.id}/check-in")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    data = response.json()

    assert set(data) == TICKET_KEYS
    assert data == {
        **ticket_payload(dataset, ticket),
        "checked_in_at": isoformat(CHECK_IN_TIME),
    }

    async with make_session.begin() as session:
        stored = await session.get(Ticket, ticket.id)
        assert stored is not None
        assert stored.checked_in_at == CHECK_IN_TIME


@time_machine.travel(CHECK_IN_TIME, tick=False)
async def test_check_in_ticket_rejects_repeated_check_in(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = organization_owner(dataset)
    ticket = ticket_to_check_in(dataset)

    first = await client.post(f"/api/tickets/{ticket.id}/check-in")
    assert first.status_code == 200

    repeated = await client.post(f"/api/tickets/{ticket.id}/check-in")
    assert repeated.status_code == 409
    assert repeated.json() == {"detail": "Ticket already checked in"}


@time_machine.travel(CHECK_IN_TIME, tick=False)
async def test_check_in_ticket_does_not_overwrite_a_concurrent_check_in(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dataset = dataset_loader.dataset
    ticket = ticket_to_check_in(dataset)
    concurrent_time = CHECK_IN_TIME - timedelta(minutes=5)
    ticket.checked_in_at = concurrent_time
    await dataset_loader.load()
    auth.user = organization_owner(dataset)

    real_get_controller = tickets_router.get_organization_controller

    async def get_controller_after_stale_read(
        session: AsyncSession,
        user: User,
        organization_id: OrganizationID,
    ) -> OrganizationController:
        controller = await real_get_controller(session, user, organization_id)
        loaded = await session.get(Ticket, ticket.id)
        assert loaded is not None
        # Simulate reading the ticket before the concurrent check-in commits:
        # the row is checked in, but this request's copy is stale.
        set_committed_value(loaded, "checked_in_at", None)
        return controller

    monkeypatch.setattr(
        tickets_router,
        "get_organization_controller",
        get_controller_after_stale_read,
    )

    response = await client.post(f"/api/tickets/{ticket.id}/check-in")

    assert response.status_code == 409
    assert response.json() == {"detail": "Ticket already checked in"}
    async with make_session.begin() as session:
        stored = await session.get(Ticket, ticket.id)
        assert stored is not None
        assert stored.checked_in_at == concurrent_time


@pytest.mark.parametrize(
    ("now", "detail"),
    [
        pytest.param(
            datetime(2026, 10, 16, 23, 59, tzinfo=UTC),
            "Event has not started",
            id="before-start",
        ),
        pytest.param(
            datetime(2026, 10, 18, 0, 1, tzinfo=UTC),
            "Event has already ended",
            id="after-end",
        ),
    ],
)
async def test_check_in_ticket_already_checked_in_reports_event_not_running(
    now: datetime,
    detail: str,
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    """A checked-in ticket reports why its event is not running.

    The event state is reported ahead of the already-checked-in conflict, so a
    caller learns why check-in is closed even for a ticket that was checked in
    earlier.

    """
    dataset = dataset_loader.dataset
    ticket = ticket_to_check_in(dataset)
    checked_in_at = CHECK_IN_TIME - timedelta(minutes=5)
    ticket.checked_in_at = checked_in_at
    await dataset_loader.load()
    auth.user = organization_owner(dataset)

    with time_machine.travel(now, tick=False):
        response = await client.post(f"/api/tickets/{ticket.id}/check-in")

    assert response.status_code == 409
    assert response.json() == {"detail": detail}

    stored = await client.get(f"/api/tickets/{ticket.id}")
    assert stored.status_code == 200
    assert stored.json()["checked_in_at"] == isoformat(checked_in_at)


@time_machine.travel(datetime(2026, 10, 16, 23, 59, tzinfo=UTC), tick=False)
async def test_check_in_ticket_before_event_start(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = organization_owner(dataset)
    ticket = ticket_to_check_in(dataset)

    response = await client.post(f"/api/tickets/{ticket.id}/check-in")
    assert response.status_code == 409
    assert response.json() == {"detail": "Event has not started"}

    async with make_session.begin() as session:
        stored = await session.get(Ticket, ticket.id)
        assert stored is not None
        assert stored.checked_in_at is None


@time_machine.travel(datetime(2026, 10, 18, 0, 1, tzinfo=UTC), tick=False)
async def test_check_in_ticket_after_event_end(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    auth.user = organization_owner(dataset)
    ticket = ticket_to_check_in(dataset)

    response = await client.post(f"/api/tickets/{ticket.id}/check-in")
    assert response.status_code == 409
    assert response.json() == {"detail": "Event has already ended"}

    async with make_session.begin() as session:
        stored = await session.get(Ticket, ticket.id)
        assert stored is not None
        assert stored.checked_in_at is None


async def test_check_in_ticket_attendee_is_forbidden(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    ticket = ticket_to_check_in(dataset)
    auth.user = next(user for user in dataset.users if user.id == ticket.user_id)

    response = await client.post(f"/api/tickets/{ticket.id}/check-in")
    assert response.status_code == 403
    assert response.json() == {
        "detail": (f"User ({auth.user.id}) is not a member of organization ({ORGANIZATION_ID})"),
    }


async def test_check_in_ticket_other_org_is_not_found(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    other_owner = next(
        member
        for member in dataset.organization_members
        if member.organization_id != ORGANIZATION_ID
        and member.permissions & OrganizationMemberPermissions.OWNER
    )
    auth.user = next(user for user in dataset.users if user.id == other_owner.user_id)
    ticket = ticket_to_check_in(dataset)

    response = await client.post(f"/api/tickets/{ticket.id}/check-in")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


async def test_check_in_ticket_member_without_owner_is_not_found(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    dataset = dataset_loader.dataset
    member = next(
        member
        for member in dataset.organization_members
        if member.organization_id == DOWNGRADED_ORGANIZATION_ID
        and member.user_id == DOWNGRADED_MEMBER_ID
    )
    member.permissions = OrganizationMemberPermissions(0)
    await dataset_loader.load()
    auth.user = next(user for user in dataset.users if user.id == DOWNGRADED_MEMBER_ID)
    ticket = next(
        ticket
        for ticket in dataset.tickets
        if ticket_organization(dataset, ticket) == DOWNGRADED_ORGANIZATION_ID
        and ticket.user_id != DOWNGRADED_MEMBER_ID
    )

    response = await client.post(f"/api/tickets/{ticket.id}/check-in")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


async def test_check_in_ticket_member_without_owner_is_forbidden(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    dataset = dataset_loader.dataset
    member = next(
        member
        for member in dataset.organization_members
        if member.organization_id == DOWNGRADED_ORGANIZATION_ID
        and member.user_id == DOWNGRADED_MEMBER_ID
    )
    member.permissions = OrganizationMemberPermissions(0)
    await dataset_loader.load()
    auth.user = next(user for user in dataset.users if user.id == DOWNGRADED_MEMBER_ID)
    ticket = next(
        ticket
        for ticket in dataset.tickets
        if ticket_organization(dataset, ticket) == DOWNGRADED_ORGANIZATION_ID
        and ticket.user_id == DOWNGRADED_MEMBER_ID
    )

    response = await client.post(f"/api/tickets/{ticket.id}/check-in")
    assert response.status_code == 403
    assert response.json() == {
        "detail": (
            f"Organization member ({DOWNGRADED_ORGANIZATION_ID}, {DOWNGRADED_MEMBER_ID}) "
            "missing permissions: OWNER"
        ),
    }


async def test_check_in_ticket_unauthenticated(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    auth.user = None
    ticket = ticket_to_check_in(dataset_loader.dataset)

    response = await client.post(f"/api/tickets/{ticket.id}/check-in")

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


async def test_check_in_ticket_not_found(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    auth.user = organization_owner(dataset_loader.dataset)

    response = await client.post(f"/api/tickets/{NONEXISTENT_ID}/check-in")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


async def test_check_in_ticket_rejects_malformed_id(client: AsyncClient) -> None:
    response = await client.post("/api/tickets/nope/check-in")

    assert_validation_error(
        response,
        loc=("path", "ticket_id"),
        error_type="uuid_parsing",
        msg_contains="Input should be a valid UUID",
    )
