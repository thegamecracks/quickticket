"""Routes for reading and managing tickets."""

import logging
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import ColumnElement, Select, or_, select, update
from sqlalchemy.orm import contains_eager
from sqlalchemy.orm.interfaces import ORMOption
from sqlalchemy.sql.functions import count
from starlette.status import HTTP_400_BAD_REQUEST, HTTP_409_CONFLICT

from quickticket.dependencies.auth import RequiredUserDep
from quickticket.dependencies.db import AsyncSessionDep
from quickticket.dependencies.http_cache import CacheControlDep
from quickticket.dependencies.models import get_organization_controller
from quickticket.models import (
    Event,
    EventID,
    Money,
    Organization,
    OrganizationID,
    OrganizationMember,
    OrganizationMemberPermissions,
    Ticket,
    TicketID,
    User,
    UserID,
    Venue,
    VenueID,
)
from quickticket.paging import (
    DateTimeFilterParams,
    DateTimeSortKey,
    KeysetPagedResponse,
    KeysetPageParams,
)

router = APIRouter(tags=["Tickets"])
log = logging.getLogger(__name__)


class PartialVenue(BaseModel):
    id: VenueID


class PartialEvent(BaseModel):
    id: EventID
    display_name: str
    category: str
    starts_at: AwareDatetime
    ends_at: AwareDatetime

    venue: PartialVenue


class PartialUser(BaseModel):
    id: UserID


class TicketRead(BaseModel):
    id: TicketID
    paid_cost: Money
    created_at: AwareDatetime
    checked_in_at: AwareDatetime | None

    event: PartialEvent
    user: PartialUser


def _visible_tickets(user: User) -> ColumnElement[bool]:
    """Build the filter for tickets the user may see.

    A user sees their own tickets anywhere, and every ticket for events in an
    organization they own.

    """
    owned_organization_ids = select(OrganizationMember.organization_id).where(
        OrganizationMember.user_id == user.id,
        OrganizationMember.permissions.bitwise_and(OrganizationMemberPermissions.OWNER)
        == OrganizationMemberPermissions.OWNER,
    )
    owned_event_ids = (
        select(Event.id).join(Event.venue).where(Venue.organization_id.in_(owned_organization_ids))
    )
    return or_(
        Ticket.user_id == user.id,
        Ticket.event_id.in_(owned_event_ids),
    )


@router.get(
    "",
    response_model=KeysetPagedResponse[TicketRead, DateTimeSortKey],
    responses={HTTP_400_BAD_REQUEST: {"description": "At least one ID filter must be supplied."}},
)
async def get_tickets(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    cache: CacheControlDep,
    page: Annotated[KeysetPageParams[DateTimeSortKey], Query()],
    dt_filter: Annotated[DateTimeFilterParams, Query()],
    user_id: Annotated[UserID | None, Query()] = None,
    event_id: Annotated[EventID | None, Query()] = None,
    venue_id: Annotated[VenueID | None, Query()] = None,
    organization_id: Annotated[OrganizationID | None, Query()] = None,
) -> dict[str, object]:
    """Get a list of tickets.

    Only tickets owned by the user or from an event owned by the organizer
    are returned.

    At least one ``*_id`` filter must be set. Returns 400 otherwise.

    """
    if user_id is None and event_id is None and venue_id is None and organization_id is None:
        raise HTTPException(400, "Must supply at least one filter")

    cache.no_store()

    query = select(Ticket)

    # Insert filter conditions between here and paged_query
    if dt_filter.after is not None:
        query = query.where(Ticket.created_at > dt_filter.after)
    if dt_filter.before is not None:
        query = query.where(Ticket.created_at < dt_filter.before)
    if user_id is not None:
        query = query.where(Ticket.user_id == user_id)
    if event_id is not None:
        query = query.where(Ticket.event_id == event_id)
    if venue_id is not None:
        query = query.join(Ticket.event).join(Event.venue).where(Venue.id == venue_id)
    if organization_id is not None:
        query = (
            query.join(Ticket.event)
            .join(Event.venue)
            .join(Venue.organization)
            .where(Organization.id == organization_id)
        )

    query = query.where(_visible_tickets(user))

    paged_query = (
        query.join(Ticket.event)
        .join(Event.venue)
        .join(Ticket.user)
        .order_by(Ticket.created_at.desc())
        .limit(page.limit)
    )
    if page.next is not None:
        # NOTE: keyset pagination breaks if there are >=limit items with the same key
        paged_query = paged_query.where(Ticket.created_at < page.next)

    paged_query = paged_query.options(*_create_options_for_get_ticket())

    items = await session.scalars(paged_query)
    items = items.all()
    # Next key must match order_by() clause
    next_key = None if len(items) < page.limit else items[-1].created_at
    # Is this slow?
    total = await session.scalar(query.with_only_columns(count(), maintain_column_froms=True))
    return {"items": items, "next": next_key, "total": total}


def _create_options_for_get_ticket() -> tuple[ORMOption, ...]:
    return (
        contains_eager(Ticket.event)
        .load_only(
            Event.id,
            Event.display_name,
            Event.category,
            Event.starts_at,
            Event.ends_at,
        )
        .contains_eager(Event.venue)
        .load_only(Venue.id),
        contains_eager(Ticket.user).load_only(User.id),
    )


def _select_tickets() -> Select[Ticket]:
    """Build a statement reading tickets with the event, venue, and user they report.

    ``contains_eager()`` reads all three relationships from the joined rows, so
    a ticket costs one query instead of four, and a query that already joins
    ``event`` or ``venue`` to filter reuses those joins instead of adding
    duplicate ones. Every relationship is many-to-one, so the joins cannot
    duplicate or drop a ticket row and any LIMIT stays exact.
    """
    return (
        select(Ticket)
        .join(Ticket.event)
        .join(Event.venue)
        .join(Ticket.user)
        .options(*_create_options_for_get_ticket())
    )


@router.get("/{ticket_id}", response_model=TicketRead)
async def get_ticket(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    cache: CacheControlDep,
    ticket_id: TicketID,
) -> Ticket:
    """Get a ticket by ID."""
    cache.no_store()
    ticket = await session.scalar(
        _select_tickets().where(Ticket.id == ticket_id, _visible_tickets(user)),
    )
    if ticket is None:
        raise HTTPException(404, "Not found")

    return ticket


@router.post(
    "/{ticket_id}/check-in",
    response_model=TicketRead,
    responses={
        HTTP_409_CONFLICT: {
            "description": "The ticket is already checked in, or its event is not running.",
        },
    },
)
async def check_in_ticket(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    cache: CacheControlDep,
    ticket_id: TicketID,
) -> Ticket:
    """Check a ticket in to its event.

    The caller must have the OWNER permission in the organization hosting the
    ticket's event. Tickets outside the caller's visibility return 404, and a
    visible ticket whose organization the caller does not own returns 403.

    Returns 409 if the current time is before the event starts or after it ends,
    or if the ticket is already checked in. The event state is reported first,
    and the write is conditional on the ticket still being unchecked, so a
    concurrent check-in cannot overwrite the arrival time.

    """
    cache.no_store()
    ticket = await session.scalar(
        _select_tickets()
        .join(Venue.organization)
        .where(Ticket.id == ticket_id, _visible_tickets(user))
        .options(
            contains_eager(Ticket.event, Event.venue, Venue.organization).load_only(
                Organization.id,
            ),
        ),
    )
    if ticket is None:
        raise HTTPException(404, "Not found")

    organization_id = ticket.event.venue.organization.id
    controller = await get_organization_controller(session, user, organization_id)
    controller.assert_permissions(OrganizationMemberPermissions.OWNER)

    now = datetime.now(UTC)
    if now < ticket.event.starts_at:
        raise HTTPException(409, "Event has not started")
    if now > ticket.event.ends_at:
        raise HTTPException(409, "Event has already ended")

    # Mitigate concurrent check-ins with UPDATE ... WHERE checked_in_at IS NULL.
    updated_id = await session.scalar(
        update(Ticket)
        .where(Ticket.id == ticket_id, Ticket.checked_in_at.is_(None))
        .values(checked_in_at=now)
        .returning(Ticket.id),
    )
    if updated_id is None:
        raise HTTPException(409, "Ticket already checked in")

    return ticket
