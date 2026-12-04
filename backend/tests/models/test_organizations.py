"""Tests for the one-owned-organization-per-user constraint."""

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from quickticket.models import (
    Organization,
    OrganizationMember,
    OrganizationMemberPermissions,
    User,
)

OWNER = OrganizationMemberPermissions.OWNER
NO_PERMISSIONS = OrganizationMemberPermissions(0)


def make_user(email: str) -> User:
    """Return an unsaved user with the given email."""
    return User(
        display_name="Test User",
        first_name="Test",
        last_name="User",
        email=email,
    )


def make_organization(
    display_name: str,
    *members: tuple[User, OrganizationMemberPermissions],
) -> Organization:
    """Return an unsaved organization whose members are the given pairs."""
    return Organization(
        display_name=display_name,
        members=[
            OrganizationMember(user=user, permissions=permissions) for user, permissions in members
        ],
    )


async def test_second_owned_organization_is_rejected(
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    async with make_session.begin() as session:
        user = make_user("owner@example.com")
        session.add(make_organization("First Organization", (user, OWNER)))
        user_id = user.id

    with pytest.raises(  # noqa: PT012
        IntegrityError,
        match=r"organization_member\.user_id",
    ):
        async with make_session.begin() as session:
            user = await session.get(User, user_id)
            assert user is not None
            session.add(make_organization("Second Organization", (user, OWNER)))


async def test_only_owner_memberships_are_unique(
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    async with make_session.begin() as session:
        owner = make_user("owner@example.com")
        other = make_user("other@example.com")
        session.add_all(
            [
                make_organization("First Organization", (owner, OWNER)),
                make_organization("Second Organization", (other, OWNER)),
                make_organization("Third Organization", (owner, NO_PERMISSIONS)),
                make_organization("Fourth Organization", (owner, NO_PERMISSIONS)),
            ],
        )
