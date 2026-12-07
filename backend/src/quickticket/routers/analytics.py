"""Routes for organization analytics."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import count

from quickticket.dependencies.auth import RequiredUserDep
from quickticket.dependencies.db import AsyncSessionDep
from quickticket.dependencies.http_cache import (
    ANALYTICS_SWR,
    ANALYTICS_TTL,
    CacheControlDep,
)
from quickticket.dependencies.models import get_organization_controller
from quickticket.models import (
    Event,
    EventID,
    OrganizationID,
    OrganizationMemberPermissions,
    Ticket,
    User,
    Venue,
    VenueID,
)

router = APIRouter(tags=["Analytics"])


class PartialVenue(BaseModel):
    id: VenueID
    display_name: str


class TicketsSoldPoint(BaseModel):
    day: date
    tickets_sold: int


class TicketsSoldSeries(BaseModel):
    period_start: date
    period_end: date
    total: int
    points: list[TicketsSoldPoint]


class BestSellingEvent(BaseModel):
    id: EventID
    display_name: str
    starts_at: AwareDatetime
    ends_at: AwareDatetime

    venue: PartialVenue
    tickets_sold: int


class BestSellingVenue(BaseModel):
    id: VenueID
    display_name: str
    tickets_sold: int


async def _assert_owner(
    session: AsyncSession,
    user: User,
    organization_id: OrganizationID,
) -> None:
    controller = await get_organization_controller(session, user, organization_id)
    controller.assert_permissions(OrganizationMemberPermissions.OWNER)


@router.get(
    "/{organization_id}/analytics/tickets-sold",
    response_model=TicketsSoldSeries,
)
async def get_tickets_sold_series(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    cache: CacheControlDep,
    organization_id: OrganizationID,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
) -> TicketsSoldSeries:
    """Get tickets sold per day over a rolling window."""
    cache.cache_for(ANALYTICS_TTL, stale_while_revalidate=ANALYTICS_SWR)
    await _assert_owner(session, user, organization_id)

    period_end = datetime.now(UTC).date()
    period_start = period_end - timedelta(days=days - 1)
    start = datetime.combine(period_start, time.min, tzinfo=UTC)
    end = datetime.combine(period_end + timedelta(days=1), time.min, tzinfo=UTC)

    day = func.date(Ticket.created_at)
    query = (
        select(day, count(Ticket.id))
        .select_from(Ticket)
        .join(Event, Ticket.event_id == Event.id)
        .join(Venue, Event.venue_id == Venue.id)
        .where(
            Venue.organization_id == organization_id,
            Ticket.created_at >= start,
            Ticket.created_at < end,
        )
        .group_by(day)
    )
    rows = (await session.execute(query)).all()
    # SQLite and PostgreSQL stringify date() as ISO 8601.
    tickets_by_day = {str(day_value): tickets_sold for day_value, tickets_sold in rows}

    points = []
    for offset in range(days):
        point_day = period_start + timedelta(days=offset)
        points.append(
            TicketsSoldPoint(
                day=point_day,
                tickets_sold=tickets_by_day.get(point_day.isoformat(), 0),
            ),
        )
    return TicketsSoldSeries(
        period_start=period_start,
        period_end=period_end,
        total=sum(point.tickets_sold for point in points),
        points=points,
    )


@router.get(
    "/{organization_id}/analytics/best-selling-events",
    response_model=list[BestSellingEvent],
)
async def get_best_selling_events(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    cache: CacheControlDep,
    organization_id: OrganizationID,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> list[BestSellingEvent]:
    """Get the organization's events ordered by tickets sold."""
    cache.cache_for(ANALYTICS_TTL, stale_while_revalidate=ANALYTICS_SWR)
    await _assert_owner(session, user, organization_id)

    tickets_sold = count(Ticket.id).label("tickets_sold")
    query = (
        select(
            Event.id,
            Event.display_name,
            Event.starts_at,
            Event.ends_at,
            Venue.id,
            Venue.display_name,
            tickets_sold,
        )
        .join(Venue, Event.venue_id == Venue.id)
        .join(Ticket, Ticket.event_id == Event.id)
        .where(Venue.organization_id == organization_id)
        .group_by(Event.id, Venue.id)
        .order_by(tickets_sold.desc(), Event.starts_at.desc(), Event.id)
        .limit(limit)
    )
    rows = (await session.execute(query)).all()
    return [
        BestSellingEvent(
            id=event_id,
            display_name=display_name,
            starts_at=starts_at,
            ends_at=ends_at,
            venue=PartialVenue(id=venue_id, display_name=venue_name),
            tickets_sold=sold,
        )
        for (
            event_id,
            display_name,
            starts_at,
            ends_at,
            venue_id,
            venue_name,
            sold,
        ) in rows
    ]


@router.get(
    "/{organization_id}/analytics/best-selling-venues",
    response_model=list[BestSellingVenue],
)
async def get_best_selling_venues(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    cache: CacheControlDep,
    organization_id: OrganizationID,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> list[BestSellingVenue]:
    """Get the organization's venues ordered by tickets sold."""
    cache.cache_for(ANALYTICS_TTL, stale_while_revalidate=ANALYTICS_SWR)
    await _assert_owner(session, user, organization_id)

    tickets_sold = count(Ticket.id).label("tickets_sold")
    query = (
        select(Venue.id, Venue.display_name, tickets_sold)
        .join(Event, Event.venue_id == Venue.id)
        .join(Ticket, Ticket.event_id == Event.id)
        .where(Venue.organization_id == organization_id)
        .group_by(Venue.id, Venue.display_name)
        .order_by(tickets_sold.desc(), Venue.display_name, Venue.id)
        .limit(limit)
    )
    rows = (await session.execute(query)).all()
    return [
        BestSellingVenue(id=venue_id, display_name=display_name, tickets_sold=sold)
        for venue_id, display_name, sold in rows
    ]
