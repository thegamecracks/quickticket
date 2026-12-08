"""Tests for organization analytics routes."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import cast
from uuid import UUID, uuid4

import pytest
import time_machine
from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from quickticket.dependencies.db import AsyncSessionDep
from quickticket.models import (
    Currency,
    Event,
    Money,
    Organization,
    OrganizationID,
    OrganizationMember,
    OrganizationMemberPermissions,
    Ticket,
    User,
    Venue,
)
from quickticket.routers.analytics import _get_tickets_sold_by_date
from tests.fixtures.auth import AuthController
from tests.fixtures.time import isoformat

NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)
NONEXISTENT_ID = UUID("00000000-0000-0000-0000-000000000000")


@dataclass(kw_only=True)
class AnalyticsSeed:
    owner: User
    outsider: User
    organization: Organization
    venue: Venue
    other_venue: Venue
    top_event: Event
    second_event: Event
    old_event: Event
    foreign_event: Event


def make_user(email: str) -> User:
    """Return an unsaved user with the given email."""
    return User(
        display_name="Analytics User",
        first_name="Analytics",
        last_name="User",
        email=email,
    )


def make_venue(organization: Organization, display_name: str) -> Venue:
    """Return an unsaved venue in the given organization."""
    return Venue(
        organization_id=organization.id,
        display_name=display_name,
        description="",
        category="",
        location_name="",
    )


def make_event(venue: Venue, display_name: str, *, starts_at: datetime) -> Event:
    """Return an unsaved event at the given venue."""
    return Event(
        venue_id=venue.id,
        display_name=display_name,
        description="",
        category="",
        starts_at=starts_at,
        ends_at=starts_at + timedelta(hours=4),
    )


def make_ticket(event: Event, user: User, *, created_at: datetime) -> Ticket:
    """Return an unsaved free ticket for the given event and user."""
    return Ticket(
        event_id=event.id,
        user_id=user.id,
        paid_cost=Money(amount=0, currency=Currency.CAD),
        created_at=created_at,
    )


@pytest.fixture
async def analytics_seed(
    make_session: async_sessionmaker[AsyncSession],
    auth: AuthController,
) -> AnalyticsSeed:
    owner = make_user("analytics.owner@example.com")
    outsider = make_user("analytics.outsider@example.com")
    organization = Organization(display_name="Analytics Organization")
    other_organization = Organization(display_name="Other Organization")
    venue = make_venue(organization, "Main Hall")
    other_venue = make_venue(organization, "Side Hall")
    foreign_venue = make_venue(other_organization, "Foreign Hall")
    top_event = make_event(venue, "Top Event", starts_at=datetime(2026, 12, 20, tzinfo=UTC))
    second_event = make_event(
        other_venue,
        "Second Event",
        starts_at=datetime(2026, 12, 18, tzinfo=UTC),
    )
    old_event = make_event(venue, "Old Event", starts_at=datetime(2026, 12, 15, tzinfo=UTC))
    foreign_event = make_event(
        foreign_venue,
        "Foreign Event",
        starts_at=datetime(2026, 12, 19, tzinfo=UTC),
    )

    tickets = [
        make_ticket(top_event, owner, created_at=datetime(2026, 12, 7, 9, tzinfo=UTC)),
        make_ticket(top_event, owner, created_at=datetime(2026, 12, 7, 10, tzinfo=UTC)),
        make_ticket(top_event, owner, created_at=datetime(2026, 12, 6, 23, tzinfo=UTC)),
        make_ticket(second_event, owner, created_at=datetime(2026, 12, 6, 12, tzinfo=UTC)),
        make_ticket(old_event, owner, created_at=datetime(2026, 11, 7, 12, tzinfo=UTC)),
        *(
            make_ticket(
                foreign_event,
                outsider,
                created_at=datetime(2026, 12, 7, 11, tzinfo=UTC),
            )
            for _ in range(5)
        ),
    ]

    async with make_session.begin() as session:
        session.add_all(
            [
                owner,
                outsider,
                organization,
                other_organization,
                OrganizationMember(
                    organization_id=organization.id,
                    user_id=owner.id,
                    permissions=OrganizationMemberPermissions.OWNER,
                ),
                venue,
                other_venue,
                foreign_venue,
                top_event,
                second_event,
                old_event,
                foreign_event,
                *tickets,
            ],
        )

    auth.user = owner
    return AnalyticsSeed(
        owner=owner,
        outsider=outsider,
        organization=organization,
        venue=venue,
        other_venue=other_venue,
        top_event=top_event,
        second_event=second_event,
        old_event=old_event,
        foreign_event=foreign_event,
    )


@time_machine.travel(NOW, tick=False)
async def test_tickets_sold_series(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
) -> None:
    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/tickets-sold",
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, max-age=30, stale-while-revalidate=60"

    data = response.json()
    assert set(data) == {"metadata", "summary", "points"}
    assert data["metadata"] == {"starts_at": "2026-11-08", "ends_at": "2026-12-07"}
    assert data["summary"] == {"tickets_sold": 4}

    points = data["points"]
    assert len(points) == 30
    assert points[0] == {"date": "2026-11-08", "tickets_sold": 0}
    assert points[-2] == {"date": "2026-12-06", "tickets_sold": 2}
    assert points[-1] == {"date": "2026-12-07", "tickets_sold": 2}

    one_day = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/tickets-sold",
        params={"days": 1},
    )
    assert one_day.status_code == 200
    assert one_day.json() == {
        "metadata": {"starts_at": "2026-12-07", "ends_at": "2026-12-07"},
        "summary": {"tickets_sold": 2},
        "points": [{"date": "2026-12-07", "tickets_sold": 2}],
    }


@pytest.mark.parametrize(
    ("now", "days", "starts_at", "ends_at"),
    [
        (datetime(2026, 12, 7, 12, tzinfo=UTC), 1, "2026-12-07", "2026-12-07"),
        (
            datetime(2026, 12, 7, 23, 59, 59, 999999, tzinfo=UTC),
            2,
            "2026-12-06",
            "2026-12-07",
        ),
        (datetime(2026, 12, 8, 0, 0, tzinfo=UTC), 2, "2026-12-07", "2026-12-08"),
        (
            datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC),
            7,
            "2026-12-25",
            "2026-12-31",
        ),
        (datetime(2027, 1, 1, 0, 0, tzinfo=UTC), 7, "2026-12-26", "2027-01-01"),
        (datetime(2024, 2, 29, 12, tzinfo=UTC), 365, "2023-03-02", "2024-02-29"),
    ],
    ids=[
        "single-day",
        "end-of-day",
        "midnight-rollover",
        "end-of-year",
        "start-of-year",
        "leap-day-full-year",
    ],
)
async def test_tickets_sold_series_window(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
    now: datetime,
    days: int,
    starts_at: str,
    ends_at: str,
) -> None:
    """The rolling window always ends on the current UTC date."""
    with time_machine.travel(now, tick=False):
        response = await client.get(
            f"/api/organizations/{analytics_seed.organization.id}/analytics/tickets-sold",
            params={"days": days},
        )

    assert response.status_code == 200
    data = response.json()
    assert data["metadata"]["starts_at"] == starts_at
    assert data["metadata"]["ends_at"] == ends_at
    assert len(data["points"]) == days
    assert [point["date"] for point in data["points"]] == [
        (date.fromisoformat(starts_at) + timedelta(days=offset)).isoformat()
        for offset in range(days)
    ]


@time_machine.travel(NOW, tick=False)
async def test_tickets_sold_series_window_is_half_open(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """The window includes its start date and excludes the date after its end."""
    boundary_tickets = [
        # Included: the first instant of the start date.
        make_ticket(
            analytics_seed.top_event,
            analytics_seed.owner,
            created_at=datetime(2026, 12, 6, 0, 0, tzinfo=UTC),
        ),
        # Excluded: the last instant before the start date.
        make_ticket(
            analytics_seed.top_event,
            analytics_seed.owner,
            created_at=datetime(2026, 12, 5, 23, 59, 59, 999999, tzinfo=UTC),
        ),
        # Included: the last instant of the end date, even though it is in the future.
        make_ticket(
            analytics_seed.top_event,
            analytics_seed.owner,
            created_at=datetime(2026, 12, 7, 23, 59, 59, 999999, tzinfo=UTC),
        ),
        # Excluded: the first instant of the date after the end.
        make_ticket(
            analytics_seed.top_event,
            analytics_seed.owner,
            created_at=datetime(2026, 12, 8, 0, 0, tzinfo=UTC),
        ),
    ]
    async with make_session.begin() as session:
        session.add_all(boundary_tickets)

    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/tickets-sold",
        params={"days": 2},
    )

    assert response.status_code == 200
    assert response.json() == {
        "metadata": {"starts_at": "2026-12-06", "ends_at": "2026-12-07"},
        "summary": {"tickets_sold": 6},
        "points": [
            {"date": "2026-12-06", "tickets_sold": 3},
            {"date": "2026-12-07", "tickets_sold": 3},
        ],
    }


@time_machine.travel(datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC), tick=False)
async def test_tickets_sold_series_zero_fills_an_empty_window(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
) -> None:
    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/tickets-sold",
        params={"days": 7},
    )

    assert response.status_code == 200
    assert response.json() == {
        "metadata": {"starts_at": "2026-12-25", "ends_at": "2026-12-31"},
        "summary": {"tickets_sold": 0},
        "points": [{"date": f"2026-12-{day}", "tickets_sold": 0} for day in range(25, 32)],
    }


class _StubExecuteResult:
    """A result whose rows are returned without touching a database."""

    def __init__(self, rows: list[tuple[object, int]]) -> None:
        self._rows = rows

    def all(self) -> list[tuple[object, int]]:
        return self._rows


class _StubExecuteSession:
    """A session whose query returns the given rows without touching a database."""

    def __init__(self, rows: list[tuple[object, int]]) -> None:
        self._rows = rows

    async def execute(self, statement: object) -> _StubExecuteResult:
        return _StubExecuteResult(self._rows)


@pytest.mark.parametrize(
    "row_date",
    ["2026-12-07", date(2026, 12, 7)],
    ids=["sqlite-text", "postgresql-date"],
)
async def test_get_tickets_sold_by_date_accepts_dialect_result(row_date: object) -> None:
    """SQLite returns date strings while psycopg returns date objects."""
    session = cast(AsyncSessionDep, _StubExecuteSession([(row_date, 3)]))

    rows = await _get_tickets_sold_by_date(
        session,
        OrganizationID(uuid4()),
        start=date(2026, 12, 7),
        end=date(2026, 12, 8),
    )

    assert rows == {date(2026, 12, 7): 3}


async def test_best_selling_events(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
) -> None:
    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/best-selling-events",
        params={"limit": 2},
    )
    assert response.status_code == 200

    data = response.json()
    assert [item["id"] for item in data] == [
        str(analytics_seed.top_event.id),
        str(analytics_seed.second_event.id),
    ]
    assert data[0] == {
        "id": str(analytics_seed.top_event.id),
        "display_name": "Top Event",
        "starts_at": isoformat(analytics_seed.top_event.starts_at),
        "ends_at": isoformat(analytics_seed.top_event.ends_at),
        "venue": {
            "id": str(analytics_seed.venue.id),
            "display_name": "Main Hall",
        },
        "tickets_sold": 3,
    }
    assert data[1]["tickets_sold"] == 1


async def test_best_selling_events_ranks_by_tickets_then_latest_start(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
) -> None:
    """Tickets sold rank events first, then the latest start time breaks ties."""
    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/best-selling-events",
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, max-age=30, stale-while-revalidate=60"

    data = response.json()
    assert [item["id"] for item in data] == [
        str(analytics_seed.top_event.id),
        str(analytics_seed.second_event.id),
        str(analytics_seed.old_event.id),
    ]
    assert [item["tickets_sold"] for item in data] == [3, 1, 1]
    assert str(analytics_seed.foreign_event.id) not in {item["id"] for item in data}


async def test_best_selling_events_excludes_events_without_tickets(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """An event that has sold no tickets is not a best-selling event."""
    unsold_event = make_event(
        analytics_seed.venue,
        "Unsold Event",
        starts_at=datetime(2026, 12, 25, tzinfo=UTC),
    )
    async with make_session.begin() as session:
        session.add(unsold_event)

    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/best-selling-events",
    )

    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [
        str(analytics_seed.top_event.id),
        str(analytics_seed.second_event.id),
        str(analytics_seed.old_event.id),
    ]


@pytest.mark.parametrize("limit", [0, 51])
async def test_best_selling_events_rejects_invalid_limit(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
    limit: int,
) -> None:
    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/best-selling-events",
        params={"limit": limit},
    )

    assert response.status_code == 422


async def test_best_selling_venues(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
) -> None:
    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/best-selling-venues",
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, max-age=30, stale-while-revalidate=60"

    data = response.json()
    assert data == [
        {
            "venue": {"id": str(analytics_seed.venue.id), "display_name": "Main Hall"},
            "tickets_sold": 4,
        },
        {
            "venue": {"id": str(analytics_seed.other_venue.id), "display_name": "Side Hall"},
            "tickets_sold": 1,
        },
    ]
    assert [set(item) for item in data] == [{"venue", "tickets_sold"}] * 2
    assert [set(item["venue"]) for item in data] == [{"id", "display_name"}] * 2


async def test_best_selling_venues_ranks_by_tickets_then_display_name(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """Tickets sold rank venues first, then the display name breaks ties."""
    alpha_venue = make_venue(analytics_seed.organization, "Alpha Hall")
    zulu_venue = make_venue(analytics_seed.organization, "Zulu Hall")
    alpha_event = make_event(
        alpha_venue,
        "Alpha Event",
        starts_at=datetime(2026, 12, 21, tzinfo=UTC),
    )
    zulu_event = make_event(
        zulu_venue,
        "Zulu Event",
        starts_at=datetime(2026, 12, 21, tzinfo=UTC),
    )
    async with make_session.begin() as session:
        session.add_all(
            [
                alpha_venue,
                zulu_venue,
                alpha_event,
                zulu_event,
                make_ticket(
                    alpha_event,
                    analytics_seed.owner,
                    created_at=datetime(2026, 12, 7, 8, tzinfo=UTC),
                ),
                make_ticket(
                    zulu_event,
                    analytics_seed.owner,
                    created_at=datetime(2026, 12, 7, 8, tzinfo=UTC),
                ),
            ],
        )

    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/best-selling-venues",
    )

    assert response.status_code == 200
    assert [(item["venue"]["display_name"], item["tickets_sold"]) for item in response.json()] == [
        ("Main Hall", 4),
        ("Alpha Hall", 1),
        ("Side Hall", 1),
        ("Zulu Hall", 1),
    ]


async def test_best_selling_venues_breaks_display_name_ties_by_id(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """Venues that share a name are ordered by ID so repeated calls agree."""
    twin_venues = [make_venue(analytics_seed.organization, "Twin Hall") for _ in range(2)]
    twin_events = [
        make_event(
            venue,
            f"Twin Event {index}",
            starts_at=datetime(2026, 12, 21, tzinfo=UTC),
        )
        for index, venue in enumerate(twin_venues)
    ]
    async with make_session.begin() as session:
        session.add_all(
            [
                *twin_venues,
                *twin_events,
                *(
                    make_ticket(
                        event,
                        analytics_seed.owner,
                        created_at=datetime(2026, 12, 7, 8, tzinfo=UTC),
                    )
                    for event in twin_events
                ),
            ],
        )

    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/best-selling-venues",
    )

    assert response.status_code == 200
    data = response.json()
    assert [
        item["venue"]["id"] for item in data if item["venue"]["display_name"] == "Twin Hall"
    ] == sorted(str(venue.id) for venue in twin_venues)


async def test_best_selling_venues_excludes_venues_without_tickets(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """A venue that has sold no tickets is not a best-selling venue."""
    unsold_venue = make_venue(analytics_seed.organization, "Unsold Hall")
    unsold_event = make_event(
        unsold_venue,
        "Unsold Event",
        starts_at=datetime(2026, 12, 25, tzinfo=UTC),
    )
    eventless_venue = make_venue(analytics_seed.organization, "Eventless Hall")
    async with make_session.begin() as session:
        session.add_all([unsold_venue, unsold_event, eventless_venue])

    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/best-selling-venues",
    )

    assert response.status_code == 200
    assert [item["venue"]["display_name"] for item in response.json()] == ["Main Hall", "Side Hall"]


async def test_best_selling_venues_sums_tickets_across_every_event(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """A venue's total sums every event it hosted, whichever user bought."""
    venue = make_venue(analytics_seed.organization, "Stadium")
    events = [
        make_event(
            venue,
            f"Stadium Event {index}",
            starts_at=datetime(2026, 12, 21 + index, tzinfo=UTC),
        )
        for index in range(3)
    ]
    async with make_session.begin() as session:
        session.add_all(
            [
                venue,
                *events,
                *(
                    make_ticket(
                        event,
                        # The outsider is not a member of the organization, but
                        # their tickets still count for the venue that sold them.
                        analytics_seed.outsider if buyer == 0 else analytics_seed.owner,
                        created_at=datetime(2026, 12, 7, 8, index, buyer, tzinfo=UTC),
                    )
                    for index, event in enumerate(events)
                    for buyer in range(2)
                ),
            ],
        )

    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/best-selling-venues",
    )

    assert response.status_code == 200
    assert response.json()[0] == {
        "venue": {"id": str(venue.id), "display_name": "Stadium"},
        "tickets_sold": 6,
    }


@pytest.mark.parametrize(
    ("limit", "expected_names"),
    [
        (1, ["Main Hall"]),
        (2, ["Main Hall", "Side Hall"]),
        (10, ["Main Hall", "Side Hall"]),
        (50, ["Main Hall", "Side Hall"]),
    ],
    ids=["one", "two", "default-limit", "max-limit"],
)
async def test_best_selling_venues_limit(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
    limit: int,
    expected_names: list[str],
) -> None:
    """The limit applies after dropping other organizations' venues.

    The foreign venue has more tickets than this organization's top venue, so
    an implementation that limited before filtering would return it instead.

    """
    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/best-selling-venues",
        params={"limit": limit},
    )

    assert response.status_code == 200
    assert [item["venue"]["display_name"] for item in response.json()] == expected_names


@pytest.mark.parametrize("limit", [0, 51])
async def test_best_selling_venues_rejects_invalid_limit(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
    limit: int,
) -> None:
    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/best-selling-venues",
        params={"limit": limit},
    )

    assert response.status_code == 422


async def test_best_selling_venues_without_venues(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
    auth: AuthController,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """An organization that owns no venues has no best-selling venues."""
    owner = make_user("analytics.venueless.owner@example.com")
    organization = Organization(display_name="Venueless Organization")
    async with make_session.begin() as session:
        session.add_all(
            [
                owner,
                organization,
                OrganizationMember(
                    organization_id=organization.id,
                    user_id=owner.id,
                    permissions=OrganizationMemberPermissions.OWNER,
                ),
            ],
        )
    auth.user = owner

    response = await client.get(
        f"/api/organizations/{organization.id}/analytics/best-selling-venues",
    )

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize(
    "path",
    [
        "tickets-sold",
        "best-selling-events",
        "best-selling-venues",
    ],
)
async def test_analytics_requires_authentication(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
    auth: AuthController,
    path: str,
) -> None:
    auth.user = None

    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/{path}",
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


@pytest.mark.parametrize(
    "path",
    [
        "tickets-sold",
        "best-selling-events",
        "best-selling-venues",
    ],
)
async def test_analytics_requires_owner(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
    auth: AuthController,
    path: str,
) -> None:
    auth.user = analytics_seed.outsider

    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/{path}",
    )

    assert response.status_code == 403
    assert response.json() == {
        "detail": (
            f"User ({analytics_seed.outsider.id}) is not a member of organization "
            f"({analytics_seed.organization.id})"
        ),
    }


@pytest.mark.parametrize(
    "path",
    [
        "tickets-sold",
        "best-selling-events",
        "best-selling-venues",
    ],
)
async def test_analytics_organization_not_found(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
    path: str,
) -> None:
    response = await client.get(
        f"/api/organizations/{NONEXISTENT_ID}/analytics/{path}",
    )

    assert response.status_code == 404


@pytest.mark.parametrize("days", [0, 366])
async def test_analytics_rejects_invalid_days(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
    days: int,
) -> None:
    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/tickets-sold",
        params={"days": days},
    )

    assert response.status_code == 422
