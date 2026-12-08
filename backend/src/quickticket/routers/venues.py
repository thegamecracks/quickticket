"""Routes for reading and managing venues."""

import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import MISSING, AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.interfaces import ORMOption
from sqlalchemy.sql.functions import count
from starlette.status import HTTP_201_CREATED, HTTP_400_BAD_REQUEST, HTTP_409_CONFLICT

from quickticket.dependencies.auth import RequiredUserDep
from quickticket.dependencies.db import AsyncSessionDep
from quickticket.dependencies.http_cache import LIST_SWR, LIST_TTL, CacheControlDep
from quickticket.dependencies.models import get_organization_controller
from quickticket.models import (
    Event,
    EventID,
    Money,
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
from quickticket.validators import DisplayNameField, filter_multiline_field, filter_oneline_field

VENUE_LIMIT = 5

router = APIRouter(tags=["Venues"])
log = logging.getLogger(__name__)


class PartialEvent(BaseModel):
    id: EventID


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

    events: list[PartialEvent]
    organization: PartialOrganization


@router.get("", response_model=KeysetPagedResponse[PartialVenue, DateTimeSortKey])
async def get_venues(
    session: AsyncSessionDep,
    cache: CacheControlDep,
    page: Annotated[KeysetPageParams[DateTimeSortKey], Query()],
    dt_filter: Annotated[DateTimeFilterParams, Query()],
) -> dict[str, object]:
    """Get a list of venues."""
    cache.cache_for(LIST_TTL, stale_while_revalidate=LIST_SWR)
    query = select(Venue)

    # Insert filter conditions between here and paged_query
    if dt_filter.after is not None:
        query = query.where(Venue.created_at > dt_filter.after)
    if dt_filter.before is not None:
        query = query.where(Venue.created_at < dt_filter.before)

    paged_query = query.order_by(Venue.created_at.desc()).limit(page.limit)
    if page.next is not None:
        # NOTE: keyset pagination breaks if there are >=limit items with the same key
        paged_query = paged_query.where(Venue.created_at < page.next)

    paged_query = paged_query.options(
        # Venue => Events
        selectinload(Venue.events).load_only(Event.id),
        # Venue => Organization
        selectinload(Venue.organization),
    )

    items = await session.scalars(paged_query)
    items = items.all()
    # Next key must match order_by() clause
    next_key = None if len(items) < page.limit else items[-1].created_at
    # Is this slow?
    total = await session.scalar(query.with_only_columns(count(), maintain_column_froms=True))
    return {"items": items, "next": next_key, "total": total}


class VenueReadEvent(BaseModel):
    id: VenueID
    created_at: AwareDatetime
    display_name: str
    description: str
    category: str
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    ticket_price: Money
    max_attendees: int


class VenueRead(BaseModel):
    id: VenueID
    created_at: AwareDatetime
    display_name: str
    description: str
    category: str
    location_name: str
    location_coords: Point | None

    events: list[VenueReadEvent]
    organization: PartialOrganization


def _create_options_for_get_venue() -> tuple[ORMOption, ...]:
    return (
        # Venue => Events
        selectinload(Venue.events),
        # Venue => Organization
        selectinload(Venue.organization),
    )


@router.get("/{venue_id}", response_model=VenueRead)
async def get_venue(
    session: AsyncSessionDep,
    cache: CacheControlDep,
    venue_id: VenueID,
) -> Venue:
    """Get a venue by ID."""
    cache.cache_for(LIST_TTL, stale_while_revalidate=LIST_SWR)
    venue = await session.get(Venue, venue_id, options=_create_options_for_get_venue())
    if venue is None:
        raise HTTPException(404, "Not found")

    return venue


VenueDescription = Annotated[str, AfterValidator(filter_multiline_field), Field(max_length=4096)]
VenueCategory = Annotated[str, AfterValidator(filter_oneline_field), Field(max_length=128)]
VenueLocationName = Annotated[str, AfterValidator(filter_oneline_field), Field(max_length=128)]


class VenueCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization_id: OrganizationID
    display_name: DisplayNameField
    description: VenueDescription
    category: VenueCategory
    location_name: VenueLocationName
    location_coords: Point | None = None


class VenueUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayNameField | MISSING = MISSING
    description: VenueDescription | MISSING = MISSING
    category: VenueCategory | MISSING = MISSING
    location_name: VenueLocationName | MISSING = MISSING
    location_coords: Point | MISSING | None = MISSING


@router.post(
    "",
    response_model=VenueRead,
    responses={
        HTTP_201_CREATED: {"description": "The venue was successfully created."},
        HTTP_409_CONFLICT: {"description": "The maximum venue limit was reached."},
    },
    status_code=HTTP_201_CREATED,
)
async def create_venue(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    venue: VenueCreate,
    request: Request,
    response: Response,
) -> Venue:
    """Create a new venue in an organization."""
    controller = await get_organization_controller(session, user, venue.organization_id)
    controller.assert_permissions(OrganizationMemberPermissions.OWNER)

    # NOTE: The count and insert are not atomic, so concurrent requests can
    # both pass this check and exceed VENUE_LIMIT. See "Known gaps" in
    # docs/architecture/backend.md for why the database does not enforce it.
    venue_count = await session.scalar(
        select(count()).where(Venue.organization_id == controller.organization.id),
    )
    assert venue_count is not None
    if venue_count >= VENUE_LIMIT:
        raise HTTPException(409, f"Reached maximum venue limit: {VENUE_LIMIT}")

    # TODO: allow venue drafts?
    venue_orm = Venue(
        organization=controller.organization,
        display_name=venue.display_name,
        description=venue.description,
        category=venue.category,
        location_name=venue.location_name,
        location_coords=venue.location_coords,
    )
    # A new venue has no events, and VenueRead serializes the collection, so mark
    # it loaded rather than letting refresh() query for an empty list.
    venue_orm.events = []
    session.add(venue_orm)
    await session.flush()

    response.headers["Location"] = str(request.url_for("get_venue", venue_id=venue_orm.id))
    return venue_orm


@router.patch(
    "/{venue_id}",
    response_model=VenueRead,
    responses={
        HTTP_400_BAD_REQUEST: {"description": "At least one field must be specified."},
    },
)
async def edit_venue(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    venue_id: VenueID,
    changes: VenueUpdate,
) -> Venue:
    """Edit a venue's details."""
    # TODO: allow venue drafts?
    venue = await session.get(Venue, venue_id, options=_create_options_for_get_venue())
    if venue is None:
        raise HTTPException(404, "Not found")

    controller = await get_organization_controller(session, user, venue.organization_id)
    controller.assert_permissions(OrganizationMemberPermissions.OWNER)

    if not changes.model_fields_set:
        raise HTTPException(400, "No fields to update")

    for name in changes.model_fields_set:
        setattr(venue, name, getattr(changes, name))

    return venue


@router.delete("/{venue_id}", deprecated=True)
async def delete_venue(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    venue_id: VenueID,
) -> None:
    """Delete a venue."""
    # TODO: check authorization by organization
    # TODO: block venue deletion if any tickets are issued
    raise HTTPException(501)


router.include_router(
    create_banner_routes(
        Venue,
        get_organization_id=lambda venue: venue.organization_id,
        options=(),
    ),
)
router.include_router(
    create_thumbnail_routes(
        Venue,
        get_organization_id=lambda venue: venue.organization_id,
        options=(),
    ),
)
