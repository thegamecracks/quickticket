"""Routes for reading and managing events."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated, Self

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import (
    MISSING,
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)
from sqlalchemy import Select, select
from sqlalchemy.orm import contains_eager, joinedload, load_only, undefer
from sqlalchemy.sql.functions import count
from starlette.status import HTTP_201_CREATED, HTTP_400_BAD_REQUEST, HTTP_409_CONFLICT

from quickticket.dependencies.auth import RequiredUserDep
from quickticket.dependencies.db import AsyncSessionDep
from quickticket.dependencies.http_cache import COUNTER_TTL, LIST_SWR, LIST_TTL, CacheControlDep
from quickticket.dependencies.models import get_organization_controller
from quickticket.dependencies.search import SearchIndexerDep
from quickticket.errors import ORMEntityNotFound
from quickticket.models import (
    Event,
    EventID,
    Money,
    Organization,
    OrganizationID,
    OrganizationMemberPermissions,
    Point,
    Venue,
    VenueID,
)
from quickticket.paging import (
    DateTimeFilterParams,
    DateTimeSortKey,
    KeysetPagedResponse,
    KeysetPageParams,
)
from quickticket.routers.images import create_banner_routes, create_thumbnail_routes
from quickticket.validators import (
    DisplayNameField,
    FutureAwareDatetime,
    filter_multiline_field,
    filter_oneline_field,
)

MIN_EVENT_DURATION = timedelta(hours=1)
MAX_EVENT_DURATION = timedelta(days=7)

router = APIRouter(tags=["Events"])
log = logging.getLogger(__name__)


class PartialOrganization(BaseModel):
    id: OrganizationID
    created_at: AwareDatetime
    display_name: str


class PartialVenue(BaseModel):
    id: VenueID
    created_at: AwareDatetime
    display_name: str
    description: str
    category: str
    location_name: str
    location_coords: Point | None

    organization: PartialOrganization


class EventRead(BaseModel):
    id: EventID
    created_at: AwareDatetime
    display_name: str
    description: str
    category: str
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    ticket_price: Money
    max_attendees: int
    tickets_sold: int

    venue: PartialVenue


@router.get("", response_model=KeysetPagedResponse[EventRead, DateTimeSortKey])
async def get_events(
    session: AsyncSessionDep,
    cache: CacheControlDep,
    page: Annotated[KeysetPageParams[DateTimeSortKey], Query()],
    dt_filter: Annotated[DateTimeFilterParams, Query()],
    organization_id: Annotated[
        OrganizationID | None,
        Query(
            description=(
                "Filter events by organization ID. Nonexistent organizations return an empty list."
            ),
        ),
    ] = None,
) -> dict[str, object]:
    """Get a list of events."""
    cache.cache_for(LIST_TTL, stale_while_revalidate=LIST_SWR)
    # TODO: sort by most tickets?
    query = select(Event).options(undefer(Event.tickets_sold))

    # Insert filter conditions between here and paged_query
    if dt_filter.after is not None:
        query = query.where(Event.created_at > dt_filter.after)
    if dt_filter.before is not None:
        query = query.where(Event.created_at < dt_filter.before)
    if organization_id is not None:
        query = (
            query.join(Event.venue)
            .join(Venue.organization)
            .where(Organization.id == organization_id)
        )

    paged_query = query.order_by(Event.created_at.desc()).limit(page.limit)
    if page.next is not None:
        # NOTE: keyset pagination breaks if there are >=limit items with the same key
        paged_query = paged_query.where(Event.created_at < page.next)

    # The venue and organization are read from the joined rows instead of a
    # second and third query. Both relationships are many-to-one, so the joins
    # cannot duplicate or drop an event row and the LIMIT stays exact.
    paged_query = (
        paged_query.join(Event.venue)
        .join(Venue.organization)
        .options(
            contains_eager(Event.venue)
            .load_only(
                Venue.id,
                Venue.created_at,
                Venue.display_name,
                Venue.description,
                Venue.category,
                Venue.location_name,
                Venue.location_coords,
            )
            .contains_eager(Venue.organization),
        )
    )

    items = await session.scalars(paged_query)
    items = items.all()
    # Next key must match order_by() clause
    next_key = None if len(items) < page.limit else items[-1].created_at
    # Is this slow?
    total = await session.scalar(query.with_only_columns(count(), maintain_column_froms=True))
    return {"items": items, "next": next_key, "total": total}


def _select_event(event_id: EventID) -> Select[Event]:
    """Build a statement reading one event with the venue and organization it reports.

    ``contains_eager()`` reads both relationships from the joined rows, so the
    event, its venue, and the venue's organization cost one query. Both
    relationships are many-to-one, so the joins cannot duplicate or drop rows.

    :param event_id: The ID of the event to read.
    """
    return (
        select(Event)
        .join(Event.venue)
        .join(Venue.organization)
        .where(Event.id == event_id)
        .options(
            undefer(Event.tickets_sold),
            contains_eager(Event.venue).contains_eager(Venue.organization),
        )
    )


@router.get("/{event_id}", response_model=EventRead)
async def get_event(
    session: AsyncSessionDep,
    cache: CacheControlDep,
    event_id: EventID,
) -> Event:
    """Get an event by ID."""
    cache.cache_for(LIST_TTL, stale_while_revalidate=LIST_SWR)
    event = await session.scalar(_select_event(event_id))
    if event is None:
        raise HTTPException(404, "Not found")

    return event


class EventTicketsSold(BaseModel):
    tickets_sold: int


@router.get("/{event_id}/tickets-sold", response_model=EventTicketsSold)
async def get_event_tickets_sold(
    session: AsyncSessionDep,
    cache: CacheControlDep,
    event_id: EventID,
) -> Event:
    """Get the number of tickets sold for an event."""
    cache.cache_for(COUNTER_TTL)
    options = [undefer(Event.tickets_sold), load_only(Event.id)]
    event = await session.get(Event, event_id, options=options)
    if event is None:
        raise HTTPException(404, "Not found")
    return event


def check_event_duration(*, starts_at: datetime, ends_at: datetime) -> None:
    duration = ends_at - starts_at
    if duration < timedelta():
        raise ValueError("starts_at must be before ends_at")
    if not MIN_EVENT_DURATION <= duration <= MAX_EVENT_DURATION:
        raise ValueError(
            f"Event duration must be between {MIN_EVENT_DURATION} and {MAX_EVENT_DURATION}",
        )


EventDescription = Annotated[str, AfterValidator(filter_multiline_field), Field(max_length=4096)]
EventCategory = Annotated[str, AfterValidator(filter_oneline_field), Field(max_length=128)]
EventMaxAttendees = Annotated[int, Field(ge=0, le=10000)]


class EventCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    venue_id: VenueID
    display_name: DisplayNameField
    description: EventDescription
    category: EventCategory
    starts_at: FutureAwareDatetime
    ends_at: FutureAwareDatetime
    max_attendees: EventMaxAttendees
    ticket_price: Money

    @model_validator(mode="after")
    def check_event_duration(self) -> Self:
        check_event_duration(starts_at=self.starts_at, ends_at=self.ends_at)
        return self


class EventUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayNameField | MISSING = MISSING
    description: EventDescription | MISSING = MISSING
    category: EventCategory | MISSING = MISSING
    starts_at: FutureAwareDatetime | MISSING = MISSING
    ends_at: FutureAwareDatetime | MISSING = MISSING
    max_attendees: EventMaxAttendees | MISSING = MISSING
    ticket_price: Money | MISSING = MISSING

    @model_validator(mode="after")
    def check_event_duration(self) -> Self:
        if self.starts_at is MISSING and self.ends_at is MISSING:
            return self
        if self.starts_at is MISSING or self.ends_at is MISSING:
            raise ValueError("Must set starts_at and ends_at together")

        check_event_duration(starts_at=self.starts_at, ends_at=self.ends_at)
        return self


@router.post(
    "",
    response_model=EventRead,
    responses={HTTP_201_CREATED: {"description": "The event was successfully created."}},
    status_code=HTTP_201_CREATED,
)
async def create_event(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    indexer: SearchIndexerDep,
    event: EventCreate,
    request: Request,
    response: Response,
) -> Event:
    """Create a new event for a venue."""
    # TODO: schedule notifications
    # TODO: allow event drafts?

    # get venue from event object to validate permissions in controller
    venue = await session.get(Venue, event.venue_id, options=[joinedload(Venue.organization)])
    if venue is None:
        raise ORMEntityNotFound(Venue, event.venue_id)

    controller = await get_organization_controller(session, user, venue.organization_id)
    controller.assert_permissions(OrganizationMemberPermissions.OWNER)

    event_orm = Event(
        display_name=event.display_name,
        description=event.description,
        venue_id=event.venue_id,
        starts_at=event.starts_at,
        ends_at=event.ends_at,
        category=event.category,
        ticket_price=event.ticket_price,
        max_attendees=event.max_attendees,
    )
    session.add(event_orm)
    await session.flush()
    # tickets_sold is a deferred column_property, so EventRead needs it read
    # back; the venue comes from the identity map without another query.
    await session.refresh(event_orm, ["tickets_sold", "venue"])
    indexer.reindex_event(event_orm)

    response.headers["Location"] = str(request.url_for("get_event", event_id=event_orm.id))
    return event_orm


@router.patch(
    "/{event_id}",
    response_model=EventRead,
    responses={
        HTTP_400_BAD_REQUEST: {"description": "At least one field must be specified."},
        HTTP_409_CONFLICT: {"description": "The event's dates are locked or the event has ended."},
    },
)
async def edit_event(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    indexer: SearchIndexerDep,
    event_id: EventID,
    changes: EventUpdate,
) -> Event:
    """Edit an event's details."""
    # TODO: schedule notifications
    # TODO: allow event drafts?
    event = await session.scalar(_select_event(event_id))
    if event is None:
        raise HTTPException(404, "Not found")

    controller = await get_organization_controller(session, user, event.venue.organization_id)
    controller.assert_permissions(OrganizationMemberPermissions.OWNER)

    if not changes.model_fields_set:
        raise HTTPException(400, "No fields to update")

    now = datetime.now(UTC)
    if now >= event.starts_at and changes.model_fields_set & {"starts_at", "ends_at"}:
        raise HTTPException(409, "Event has started and its dates can no longer be changed")
    if now >= event.ends_at:
        raise HTTPException(409, "Event has ended and can no longer be edited")

    for name in changes.model_fields_set:
        setattr(event, name, getattr(changes, name))

    indexer.reindex_event(event)
    return event


@router.delete("/{event_id}", deprecated=True)
async def delete_event(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    event_id: EventID,
) -> None:
    """Delete an event."""
    # TODO: check authorization by organization
    # TODO: block event deletion if any tickets are issued
    # TODO: dispatch a search sync once deletion is implemented
    raise HTTPException(501)


router.include_router(
    create_banner_routes(
        Event,
        get_organization_id=lambda event: event.venue.organization_id,
        # Only the venue's organization ID is read, so don't load the rest of
        # the venue row just to reach it.
        options=(joinedload(Event.venue).load_only(Venue.organization_id),),
    ),
)
router.include_router(
    create_thumbnail_routes(
        Event,
        get_organization_id=lambda event: event.venue.organization_id,
        options=(joinedload(Event.venue).load_only(Venue.organization_id),),
    ),
)
