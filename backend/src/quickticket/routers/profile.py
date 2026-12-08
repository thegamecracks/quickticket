"""Routes for the current user's profile and related collections."""

import logging

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import MISSING, AwareDatetime, BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import count
from starlette.status import HTTP_201_CREATED, HTTP_400_BAD_REQUEST, HTTP_409_CONFLICT

from quickticket.dependencies.auth import RequiredUserDep
from quickticket.dependencies.db import AsyncSessionDep
from quickticket.dependencies.http_cache import CacheControlDep
from quickticket.models import (
    Location,
    LocationID,
    OrganizationID,
    OrganizationMember,
    OrganizationMemberPermissions,
    Point,
    User,
    UserID,
)
from quickticket.validators import DisplayNameField, FormattedAddressField

LOCATION_LIMIT = 20

router = APIRouter(tags=["Profiles"])
log = logging.getLogger(__name__)


class ProfileLocation(BaseModel):
    id: LocationID
    created_at: AwareDatetime
    display_name: str
    location_coords: Point
    formatted_address: str


class ProfileOrganizationMember(BaseModel):
    organization_id: OrganizationID
    user_id: UserID
    permissions: OrganizationMemberPermissions
    joined_at: AwareDatetime


class Profile(BaseModel):
    id: UserID
    created_at: AwareDatetime
    display_name: str
    first_name: str
    last_name: str
    email: str


@router.get("/@me", response_model=Profile)
async def profile_me(user: RequiredUserDep, cache: CacheControlDep) -> User:
    """Retrieve the current user."""
    cache.no_store()
    return user


@router.get("/@me/locations", response_model=list[ProfileLocation])
async def profile_locations(
    session: AsyncSessionDep,
    user: RequiredUserDep,
    cache: CacheControlDep,
) -> list[Location]:
    """Retrieve the user's locations."""
    cache.no_store()
    # Selecting the locations mirrors User.locations' ordering without the
    # refresh() round trip that expires and re-reads the user first.
    locations = await session.scalars(
        select(Location)
        .where(Location.user_id == user.id)
        .order_by(Location.created_at, Location.id),
    )
    return list(locations)


async def _get_location_from_user(
    session: AsyncSession,
    user: User,
    location_id: LocationID,
) -> Location:
    """Retrieve one of the user's locations, hiding locations they do not own."""
    query = select(Location).where(Location.id == location_id, Location.user_id == user.id)
    location = await session.scalar(query)
    if location is None:
        raise HTTPException(404, "Not found")
    return location


class ProfileLocationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayNameField
    formatted_address: FormattedAddressField
    location_coords: Point


@router.post(
    "/@me/locations",
    response_model=ProfileLocation,
    responses={
        HTTP_201_CREATED: {"description": "The location was successfully created."},
        HTTP_409_CONFLICT: {"description": "The maximum saved location limit was reached."},
    },
    status_code=HTTP_201_CREATED,
)
async def create_profile_location(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    location: ProfileLocationCreate,
    request: Request,
    response: Response,
) -> Location:
    """Create a new location for the current user."""
    # NOTE: The count and insert are not atomic, so concurrent requests can
    # both pass this check and exceed LOCATION_LIMIT. See "Known gaps" in
    # docs/architecture/backend.md for why the database does not enforce it.
    query = select(count()).where(Location.user_id == user.id)
    location_count = await session.scalar(query)
    assert location_count is not None

    if location_count >= LOCATION_LIMIT:
        raise HTTPException(409, f"Reached maximum saved location limit: {LOCATION_LIMIT}")

    location_orm = Location(
        user_id=user.id,
        display_name=location.display_name,
        location_coords=location.location_coords,
        formatted_address=location.formatted_address,
    )
    session.add(location_orm)
    await session.flush()

    response.headers["Location"] = str(
        request.url_for("get_profile_location", location_id=location_orm.id),
    )
    return location_orm


@router.get("/@me/locations/{location_id}", response_model=ProfileLocation)
async def get_profile_location(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    cache: CacheControlDep,
    location_id: LocationID,
) -> Location:
    """Get one of the current user's locations."""
    cache.no_store()
    return await _get_location_from_user(session, user, location_id)


class ProfileLocationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayNameField | MISSING = MISSING
    location_coords: Point | MISSING = MISSING
    formatted_address: FormattedAddressField | MISSING = MISSING


@router.patch(
    "/@me/locations/{location_id}",
    response_model=ProfileLocation,
    responses={
        HTTP_400_BAD_REQUEST: {"description": "At least one field must be specified."},
    },
)
async def edit_profile_location(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    location_id: LocationID,
    changes: ProfileLocationUpdate,
) -> Location:
    """Edit one of the current user's locations."""
    location = await _get_location_from_user(session, user, location_id)

    if not changes.model_fields_set:
        raise HTTPException(400, "No fields to update")

    for name in changes.model_fields_set:
        setattr(location, name, getattr(changes, name))

    return location


@router.delete("/@me/locations/{location_id}", status_code=204)
async def delete_profile_location(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    location_id: LocationID,
) -> None:
    """Delete one of the current user's locations."""
    location = await _get_location_from_user(session, user, location_id)
    await session.delete(location)


@router.get("/@me/organizations/members", response_model=list[ProfileOrganizationMember])
async def profile_organization_members(
    session: AsyncSessionDep,
    user: RequiredUserDep,
    cache: CacheControlDep,
) -> list[OrganizationMember]:
    """Retrieve the user's organization members."""
    cache.no_store()
    # Selecting the members mirrors User.organization_members' ordering without
    # the refresh() round trip that expires and re-reads the user first.
    members = await session.scalars(
        select(OrganizationMember)
        .where(OrganizationMember.user_id == user.id)
        .order_by(OrganizationMember.joined_at, OrganizationMember.organization_id),
    )
    return list(members)
