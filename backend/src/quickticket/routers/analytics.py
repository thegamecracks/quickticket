"""Routes for organization analytics."""

from collections.abc import AsyncIterator, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import func, select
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

    @classmethod
    def from_rows(cls, tickets_sold_by_date: Sequence[tuple[date, int]], /) -> TicketsSoldSeries:
        return cls(
            period_start=min(tickets_sold_by_date)[0],
            period_end=max(tickets_sold_by_date)[0],
            total=sum(tickets_sold for _, tickets_sold in tickets_sold_by_date),
            points=[
                TicketsSoldPoint(day=ticket_date, tickets_sold=tickets_sold)
                for ticket_date, tickets_sold in tickets_sold_by_date
            ],
        )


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


def _calculate_start_end_period(duration: timedelta) -> tuple[date, date]:
    """Calculate the start and end periods for a series.

    For example, given now = 2026-12-08T12:34:50Z and a desired span of two days,
    return 2026-12-07 until 2026-12-09, always offset by one day ahead.

    """
    assert duration.total_seconds() > 0
    offset = timedelta(days=1)

    now = datetime.now(UTC)
    end = (now + offset).date()
    start = end - duration

    return start, end


async def _stream_tickets_sold_by_date(
    session: AsyncSessionDep,
    organization_id: OrganizationID,
    *,
    start: date,
    end: date,
) -> AsyncIterator[tuple[date, int]]:
    """Fetch the sum of tickets sold by an organization grouped by date.

    Does not yield rows for dates with zero tickets sold.

    :param session: The session to query on.
    :param organization_id: The organization ID to count tickets for.
    :param start: The start date, inclusive.
    :param end: The end date, exclusive.

    """
    day = func.date(Ticket.created_at)
    query = (
        select(day, count(Ticket.id))
        .select_from(Ticket)
        .join(Ticket.event)
        .join(Event.venue)
        .where(
            Venue.organization_id == organization_id,
            Ticket.created_at >= start,
            Ticket.created_at < end,
        )
        .group_by(day)
    )
    async for ticket_date_db, tickets_sold in await session.stream(query):
        ticket_date = ticket_date_db
        if not isinstance(ticket_date, date):  # SQLite returns ISO 8601 strings
            ticket_date = date.fromisoformat(ticket_date)

        yield ticket_date, tickets_sold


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

    controller = await get_organization_controller(session, user, organization_id)
    controller.assert_permissions(OrganizationMemberPermissions.OWNER)

    duration = timedelta(days=days)
    start, end = _calculate_start_end_period(duration)
    tickets_sold_by_date = {start + timedelta(days=i): 0 for i in range(days)}

    stream = _stream_tickets_sold_by_date(session, organization_id, start=start, end=end)
    rows = {ticket_date: tickets_sold async for ticket_date, tickets_sold in stream}
    tickets_sold_by_date.update(rows)

    tickets_sold_by_date = sorted(tickets_sold_by_date.items())
    return TicketsSoldSeries.from_rows(tickets_sold_by_date)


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

    controller = await get_organization_controller(session, user, organization_id)
    controller.assert_permissions(OrganizationMemberPermissions.OWNER)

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

    controller = await get_organization_controller(session, user, organization_id)
    controller.assert_permissions(OrganizationMemberPermissions.OWNER)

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
