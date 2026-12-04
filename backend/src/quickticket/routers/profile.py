"""Routes for the current user's profile and related collections."""

import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import MISSING, AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.status import HTTP_201_CREATED, HTTP_400_BAD_REQUEST

from quickticket.dependencies.auth import RequiredUserDep
from quickticket.dependencies.db import AsyncSessionDep
from quickticket.models import (
    Address,
    AddressID,
    OrganizationID,
    OrganizationMember,
    OrganizationMemberPermissions,
    User,
    UserID,
)
from quickticket.validators import filter_oneline_field

router = APIRouter(tags=["Profiles"])
log = logging.getLogger(__name__)


class ProfileAddress(BaseModel):
    id: AddressID
    line_1: str
    line_2: str
    city: str
    province: str
    postal_code: str


AddressLine = Annotated[
    str,
    AfterValidator(filter_oneline_field),
    Field(min_length=1, max_length=128),
]
AddressLineOptional = Annotated[str, AfterValidator(filter_oneline_field), Field(max_length=128)]


class ProfileAddressCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_1: AddressLine
    line_2: AddressLineOptional = ""
    city: AddressLine
    province: AddressLine
    postal_code: AddressLine


class ProfileAddressUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_1: AddressLine | MISSING = MISSING
    line_2: AddressLineOptional | MISSING = MISSING
    city: AddressLine | MISSING = MISSING
    province: AddressLine | MISSING = MISSING
    postal_code: AddressLine | MISSING = MISSING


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
async def profile_me(user: RequiredUserDep) -> User:
    """Retrieve the current user."""
    return user


@router.get("/@me/addresses", response_model=list[ProfileAddress])
async def profile_addresses(session: AsyncSessionDep, user: RequiredUserDep) -> list[Address]:
    """Retrieve the user's addresses."""
    await session.refresh(user, ["addresses"])
    return user.addresses


async def _get_profile_address(
    session: AsyncSession,
    user: User,
    address_id: AddressID,
) -> Address:
    """Retrieve one of the user's addresses, hiding addresses they do not own."""
    address = await session.scalar(
        select(Address).where(Address.id == address_id, Address.user_id == user.id),
    )
    if address is None:
        raise HTTPException(404, "Not found")
    return address


@router.post(
    "/@me/addresses",
    response_model=ProfileAddress,
    responses={
        HTTP_201_CREATED: {"description": "The address was successfully created."},
    },
    status_code=HTTP_201_CREATED,
)
async def create_profile_address(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    address: ProfileAddressCreate,
    request: Request,
    response: Response,
) -> Address:
    """Create a new address for the current user."""
    address_orm = Address(user_id=user.id, **address.model_dump())
    session.add(address_orm)
    await session.flush()

    response.headers["Location"] = str(
        request.url_for("get_profile_address", address_id=address_orm.id),
    )
    return address_orm


@router.get("/@me/addresses/{address_id}", response_model=ProfileAddress)
async def get_profile_address(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    address_id: AddressID,
) -> Address:
    """Get one of the current user's addresses."""
    return await _get_profile_address(session, user, address_id)


@router.patch(
    "/@me/addresses/{address_id}",
    response_model=ProfileAddress,
    responses={
        HTTP_400_BAD_REQUEST: {"description": "At least one field must be specified."},
    },
)
async def edit_profile_address(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    address_id: AddressID,
    changes: ProfileAddressUpdate,
) -> Address:
    """Edit one of the current user's addresses."""
    address = await _get_profile_address(session, user, address_id)

    if not changes.model_fields_set:
        raise HTTPException(400, "No fields to update")

    for name in changes.model_fields_set:
        setattr(address, name, getattr(changes, name))

    return address


@router.delete("/@me/addresses/{address_id}", status_code=204)
async def delete_profile_address(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    address_id: AddressID,
) -> None:
    """Delete one of the current user's addresses."""
    address = await _get_profile_address(session, user, address_id)
    await session.delete(address)


@router.get("/@me/organizations/members", response_model=list[ProfileOrganizationMember])
async def profile_organization_members(
    session: AsyncSessionDep,
    user: RequiredUserDep,
) -> list[OrganizationMember]:
    """Retrieve the user's organization members."""
    await session.refresh(user, ["organization_members"])
    return user.organization_members
