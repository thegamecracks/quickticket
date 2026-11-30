from datetime import UTC, date, datetime, time, timedelta

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from quickticket.dependencies.auth import RequiredUserDep
from quickticket.dependencies.db import AsyncSessionDep
from quickticket.dependencies.models import get_organization_controller
from quickticket.models import (
    Currency,
    Event,
    Money,
    OrganizationID,
    OrganizationMemberPermissions,
    Ticket,
    Venue,
)

router = APIRouter(tags=["Organizations"])

# Daily buckets for the last 30 days, including today.
TICKETS_SOLD_WINDOW_DAYS = 30


class DailyTicketsSold(BaseModel):
    date: date
    tickets_sold: int


class TicketsSoldAnalytics(BaseModel):
    starts_on: date
    ends_on: date
    points: list[DailyTicketsSold]
    tickets_sold: int
    earnings: list[Money]


def _get_tickets_sold_window(now: datetime) -> tuple[datetime, datetime, date, date]:
    """Return ``[start, end)`` in UTC plus the inclusive calendar dates."""
    ends_on = now.astimezone(UTC).date()
    starts_on = ends_on - timedelta(days=TICKETS_SOLD_WINDOW_DAYS - 1)
    window_start = datetime.combine(starts_on, time.min, tzinfo=UTC)
    window_end = datetime.combine(ends_on + timedelta(days=1), time.min, tzinfo=UTC)
    return window_start, window_end, starts_on, ends_on


async def _load_tickets_sold(
    session: AsyncSession,
    organization_id: OrganizationID,
    *,
    now: datetime,
) -> TicketsSoldAnalytics:
    window_start, window_end, starts_on, ends_on = _get_tickets_sold_window(now)
    statement = (
        select(Ticket.created_at, Ticket.paid_cost)
        .join(Ticket.event)
        .join(Event.venue)
        .where(
            Venue.organization_id == organization_id,
            Ticket.created_at >= window_start,
            Ticket.created_at < window_end,
        )
    )
    rows = (await session.execute(statement)).all()

    counts: dict[date, int] = {}
    earnings: dict[Currency, int] = {}
    for created_at, paid_cost in rows:
        sold_on = created_at.astimezone(UTC).date()
        counts[sold_on] = counts.get(sold_on, 0) + 1
        earnings[paid_cost.currency] = earnings.get(paid_cost.currency, 0) + paid_cost.amount

    points: list[DailyTicketsSold] = []
    for offset in range(TICKETS_SOLD_WINDOW_DAYS):
        sold_on = starts_on + timedelta(days=offset)
        points.append(DailyTicketsSold(date=sold_on, tickets_sold=counts.get(sold_on, 0)))

    return TicketsSoldAnalytics(
        starts_on=starts_on,
        ends_on=ends_on,
        points=points,
        tickets_sold=sum(point.tickets_sold for point in points),
        earnings=[
            Money(amount=earnings[currency], currency=currency) for currency in sorted(earnings)
        ],
    )


@router.get(
    "/{organization_id}/analytics/tickets-sold",
    response_model=TicketsSoldAnalytics,
)
async def get_organization_tickets_sold(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    organization_id: OrganizationID,
) -> TicketsSoldAnalytics:
    """Tickets sold per day for the last 30 days.

    Only an organization owner can view this. Earnings are the paid cost of
    those tickets, summed by currency.
    """
    controller = await get_organization_controller(session, user, organization_id)
    controller.assert_permissions(OrganizationMemberPermissions.OWNER)
    return await _load_tickets_sold(session, organization_id, now=datetime.now(UTC))
