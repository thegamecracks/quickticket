"""SQLAlchemy models for organizations and their members."""

from __future__ import annotations

from enum import IntFlag
from typing import TYPE_CHECKING
from uuid import uuid7

from sqlalchemy import BigInteger, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from quickticket.identifiers import generate_public_id
from quickticket.models.base import Base
from quickticket.models.types import OrganizationID, UserID, current_timestamp, str_128
from quickticket.models.users import User

if TYPE_CHECKING:
    from quickticket.models.events import Venue

__all__ = (
    "Organization",
    "OrganizationMember",
    "OrganizationMemberPermissions",
)


class Organization(Base, kw_only=True, repr=False):
    __tablename__ = "organization"

    id: Mapped[OrganizationID] = mapped_column(
        "organization_id",
        primary_key=True,
        default_factory=uuid7,
    )
    public_id: Mapped[str] = mapped_column(
        String(6),
        default_factory=generate_public_id,
        unique=True,
        index=True,
    )

    # Required
    display_name: Mapped[str_128]

    # Optional
    created_at: Mapped[current_timestamp] = mapped_column(default=None, index=True)

    # Relationships
    members: Mapped[list[OrganizationMember]] = relationship(
        default_factory=list,
        back_populates="organization",
        passive_deletes=True,
    )
    venues: Mapped[list[Venue]] = relationship(
        default_factory=list,
        back_populates="organization",
        passive_deletes=True,
    )


class OrganizationMemberPermissions(IntFlag):
    # HACK:
    # In a future release an organization might allow multiple managers,
    # so calling this an owner permission is probably not correct.
    # Consider role-based access control instead?
    OWNER = 1


_OWNER_BIT = OrganizationMemberPermissions.OWNER.value
"""The OWNER permission as an integer, for use in SQL predicates."""

_OWNER_PREDICATE = text(f"(permissions & {_OWNER_BIT}) = {_OWNER_BIT}")
"""Matches members whose permissions include the OWNER bit."""


class OrganizationMember(Base, kw_only=True, repr=False):
    __tablename__ = "organization_member"
    __table_args__ = (
        # uq_organization_member_user_id_owner
        #
        # A user owns at most one organization. The route checks this before
        # inserting, but a check-then-insert is not atomic: two concurrent
        # creates can both pass. This partial unique index is the backstop.
        Index(
            "uq_organization_member_user_id_owner",
            "user_id",
            unique=True,
            sqlite_where=_OWNER_PREDICATE,
            postgresql_where=_OWNER_PREDICATE,
        ),
    )

    # Required
    organization_id: Mapped[OrganizationID] = mapped_column(
        ForeignKey("organization.organization_id", ondelete="CASCADE"),
        default=None,
        primary_key=True,
    )
    user_id: Mapped[UserID] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"),
        default=None,
        primary_key=True,
        index=True,
    )
    permissions: Mapped[OrganizationMemberPermissions] = mapped_column(
        BigInteger,
        default=OrganizationMemberPermissions(0),
    )

    # Optional
    joined_at: Mapped[current_timestamp] = mapped_column(default=None)

    # Relationships
    organization: Mapped[Organization] = relationship(
        default=None,
        back_populates="members",
    )
    user: Mapped[User] = relationship(
        default=None,
        back_populates="organization_members",
    )
