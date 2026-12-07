"""Tests for organization analytics routes."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
import time_machine
from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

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
    assert set(data) == {"period_start", "period_end", "total", "points"}
    assert data["period_start"] == "2026-11-08"
    assert data["period_end"] == "2026-12-07"
    assert data["total"] == 4

    points = data["points"]
    assert len(points) == 30
    assert points[0] == {"day": "2026-11-08", "tickets_sold": 0}
    assert points[-2] == {"day": "2026-12-06", "tickets_sold": 2}
    assert points[-1] == {"day": "2026-12-07", "tickets_sold": 2}

    one_day = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/tickets-sold",
        params={"days": 1},
    )
    assert one_day.status_code == 200
    assert one_day.json() == {
        "period_start": "2026-12-07",
        "period_end": "2026-12-07",
        "total": 2,
        "points": [{"day": "2026-12-07", "tickets_sold": 2}],
    }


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


async def test_best_selling_venues(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
) -> None:
    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/best-selling-venues",
    )
    assert response.status_code == 200

    assert response.json() == [
        {
            "id": str(analytics_seed.venue.id),
            "display_name": "Main Hall",
            "tickets_sold": 4,
        },
        {
            "id": str(analytics_seed.other_venue.id),
            "display_name": "Side Hall",
            "tickets_sold": 1,
        },
    ]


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


async def test_analytics_organization_not_found(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
) -> None:
    response = await client.get(
        f"/api/organizations/{NONEXISTENT_ID}/analytics/tickets-sold",
    )

    assert response.status_code == 404


async def test_analytics_rejects_invalid_days(
    client: AsyncClient,
    analytics_seed: AnalyticsSeed,
) -> None:
    response = await client.get(
        f"/api/organizations/{analytics_seed.organization.id}/analytics/tickets-sold",
        params={"days": 0},
    )

    assert response.status_code == 422
