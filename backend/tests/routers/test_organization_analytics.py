from datetime import UTC, date, datetime, timedelta

from httpx2 import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from quickticket.models import (
    Currency,
    Money,
    OrganizationID,
    OrganizationMemberPermissions,
    Ticket,
    User,
)
from tests.conftest import AuthController, DatasetLoader
from tests.dataset import Dataset


def _url(organization_id: object) -> str:
    return f"/api/organizations/{organization_id}/analytics/tickets-sold"


def _owner(dataset: Dataset, organization_id: OrganizationID) -> User:
    member = next(
        (
            item
            for item in dataset.organization_members
            if item.organization_id == organization_id
            and (item.permissions & OrganizationMemberPermissions.OWNER)
        ),
        None,
    )
    assert member is not None
    user = next((item for item in dataset.users if item.id == member.user_id), None)
    assert user is not None
    return user


async def test_tickets_sold_empty_organization(
    auth: AuthController,
    client: AsyncClient,
) -> None:
    assert auth.user is not None
    created = await client.post("/api/organizations", json={"display_name": "Empty Organization"})
    assert created.status_code == 201
    organization_id = created.json()["id"]

    response = await client.get(_url(organization_id))
    assert response.status_code == 200
    data = response.json()

    assert set(data) == {"starts_on", "ends_on", "points", "tickets_sold", "earnings"}
    starts_on = date.fromisoformat(data["starts_on"])
    ends_on = date.fromisoformat(data["ends_on"])
    assert ends_on - starts_on == timedelta(days=29)
    assert data["tickets_sold"] == 0
    assert data["earnings"] == []
    assert [point["date"] for point in data["points"]] == [
        (starts_on + timedelta(days=offset)).isoformat() for offset in range(30)
    ]
    assert all(point["tickets_sold"] == 0 for point in data["points"])
    assert set(data["points"][0]) == {"date", "tickets_sold"}


async def test_tickets_sold_counts_window_and_earnings(
    auth: AuthController,
    client: AsyncClient,
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    venues_by_id = {venue.id: venue for venue in dataset.venues}
    organization_id = next(venues_by_id[event.venue_id].organization_id for event in dataset.events)
    org_venue_ids = {
        venue.id for venue in dataset.venues if venue.organization_id == organization_id
    }
    org_event_ids = {event.id for event in dataset.events if event.venue_id in org_venue_ids}
    event = next(item for item in dataset.events if item.id in org_event_ids)
    other_event = next(item for item in dataset.events if item.id not in org_event_ids)
    auth.user = _owner(dataset, organization_id)

    now = datetime.now(UTC)
    yesterday = now - timedelta(days=1)
    inside_edge = now - timedelta(days=29)
    outside_edge = now - timedelta(days=30)
    buyer_id = dataset.users[0].id

    async with make_session.begin() as session:
        # Seeded tickets are stamped at insert time, which is inside the window.
        existing = await session.scalars(select(Ticket).where(Ticket.event_id.in_(org_event_ids)))
        for ticket in existing:
            ticket.created_at = outside_edge

        session.add_all(
            [
                Ticket(
                    event_id=event.id,
                    user_id=buyer_id,
                    paid_cost=Money(amount=100, currency=Currency.CAD),
                    created_at=inside_edge,
                ),
                Ticket(
                    event_id=event.id,
                    user_id=buyer_id,
                    paid_cost=Money(amount=1500, currency=Currency.CAD),
                    created_at=yesterday,
                ),
                Ticket(
                    event_id=event.id,
                    user_id=buyer_id,
                    paid_cost=Money(amount=500, currency=Currency.USD),
                    created_at=yesterday,
                ),
                Ticket(
                    event_id=event.id,
                    user_id=buyer_id,
                    paid_cost=Money(amount=2500, currency=Currency.CAD),
                    created_at=now,
                ),
                # A recent ticket for another organization must not be counted.
                Ticket(
                    event_id=other_event.id,
                    user_id=buyer_id,
                    paid_cost=Money(amount=99999, currency=Currency.CAD),
                    created_at=now,
                ),
            ],
        )

    response = await client.get(_url(organization_id))
    assert response.status_code == 200
    data = response.json()

    def sold_on(moment: datetime) -> int | None:
        key = moment.astimezone(UTC).date().isoformat()
        point = next((item for item in data["points"] if item["date"] == key), None)
        if point is None:
            return None
        return point["tickets_sold"]

    assert sold_on(inside_edge) == 1
    assert sold_on(yesterday) == 2
    assert sold_on(now) == 1
    assert sold_on(outside_edge) is None
    assert data["tickets_sold"] == 4
    assert data["earnings"] == [
        {"amount": 4100, "currency": "CAD"},
        {"amount": 500, "currency": "USD"},
    ]


async def test_tickets_sold_unauthenticated(
    auth: AuthController,
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    organization = dataset_loader.dataset.organizations[0]
    auth.user = None

    response = await client.get(_url(organization.id))
    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


async def test_tickets_sold_other_organization_owner(
    auth: AuthController,
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    organization = dataset.organizations[0]
    other = next(item for item in dataset.organizations if item.id != organization.id)
    auth.user = _owner(dataset, other.id)

    response = await client.get(_url(organization.id))
    assert response.status_code == 403
    assert response.json() == {
        "detail": (f"User ({auth.user.id}) is not a member of organization ({organization.id})"),
    }


async def test_tickets_sold_member_without_owner(
    auth: AuthController,
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    dataset = dataset_loader.dataset
    organization = dataset.organizations[0]
    member = next(
        item for item in dataset.organization_members if item.organization_id == organization.id
    )
    member.permissions = OrganizationMemberPermissions(0)
    await dataset_loader.load()
    auth.user = next(user for user in dataset.users if user.id == member.user_id)

    response = await client.get(_url(organization.id))
    assert response.status_code == 403
    assert response.json() == {
        "detail": (
            f"Organization member ({organization.id}, {auth.user.id}) missing permissions: OWNER"
        ),
    }


async def test_tickets_sold_organization_not_found(
    auth: AuthController,
    client: AsyncClient,
) -> None:
    assert auth.user is not None
    response = await client.get(_url("00000000-0000-0000-0000-000000000000"))
    assert response.status_code == 404
    assert response.json() == {
        "detail": "Organization not found: 00000000-0000-0000-0000-000000000000",
    }


async def test_tickets_sold_invalid_organization_id(client: AsyncClient) -> None:
    response = await client.get(_url("not-a-uuid"))
    assert response.status_code == 422
