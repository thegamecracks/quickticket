"""SQLAlchemy models for users, identities, locations, and notifications."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import uuid7

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from quickticket.models.base import Base
from quickticket.models.types import (
    LocationID,
    NotificationID,
    Point,
    UserID,
    can_cascade_delete,
    current_timestamp,
    str_128,
    str_256,
    str_1024,
    str_4096,
)

if TYPE_CHECKING:
    from quickticket.models.events import Ticket
    from quickticket.models.organizations import Organization, OrganizationMember
    from quickticket.models.purchase_orders import PurchaseOrder
    from quickticket.models.storage import StorageObject

__all__ = (
    "Location",
    "Notification",
    "OpenIDIdentity",
    "User",
)


class User(Base, kw_only=True, repr=False):
    __tablename__ = "users"

    id: Mapped[UserID] = mapped_column("user_id", primary_key=True, default_factory=uuid7)

    # Required
    display_name: Mapped[str_128]
    first_name: Mapped[str_128]
    last_name: Mapped[str_128]
    email: Mapped[str_256] = mapped_column(unique=True)

    # Optional
    created_at: Mapped[current_timestamp] = mapped_column(default=None, index=True)

    # Relationships
    locations: Mapped[list[Location]] = relationship(
        default_factory=list,
        back_populates="user",
        order_by="Location.created_at, Location.id",
        **can_cascade_delete,
    )
    notifications: Mapped[list[Notification]] = relationship(
        default_factory=list,
        back_populates="user",
        **can_cascade_delete,
    )
    openid_identities: Mapped[list[OpenIDIdentity]] = relationship(
        default_factory=list,
        back_populates="user",
        **can_cascade_delete,
    )
    organizations: Mapped[list[Organization]] = relationship(
        default_factory=list,
        # back_populates="users",
        secondary="organization_member",
        viewonly=True,
    )
    organization_members: Mapped[list[OrganizationMember]] = relationship(
        default_factory=list,
        back_populates="user",
        passive_deletes=True,
        order_by="OrganizationMember.joined_at, OrganizationMember.organization_id",
    )
    storage_objects: Mapped[list[StorageObject]] = relationship(
        default_factory=list,
        back_populates="user",
        passive_deletes=True,
    )
    tickets: Mapped[list[Ticket]] = relationship(
        default_factory=list,
        back_populates="user",
        **can_cascade_delete,
    )
    purchase_orders: Mapped[list[PurchaseOrder]] = relationship(
        default_factory=list,
        back_populates="user",
        **can_cascade_delete,
    )


class OpenIDIdentity(Base, kw_only=True, repr=False):
    __tablename__ = "openid_identity"

    # Required
    issuer: Mapped[str] = mapped_column(String(2000), primary_key=True)
    """The OpenID provider that issued this identity."""
    sub: Mapped[str] = mapped_column(String(2000), primary_key=True)
    """The provider's unique identifier for this user."""
    user_id: Mapped[UserID] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"),
        default=None,
        index=True,
    )
    """The user that linked this provider's identity."""

    # Optional
    access_token: Mapped[str | None] = mapped_column(default=None)
    """The last known access token received from this provider.

    Needed to authenticate to the Authorization Server.

    """
    access_token_expiry: Mapped[datetime | None] = mapped_column(default=None)
    """When the access token will expire, e.g. 5 minutes."""
    refresh_token: Mapped[str | None] = mapped_column(default=None)
    """The last known refresh token received from this provider.

    Needed to refresh the access token from the Authorization Server.

    """
    refresh_token_expiry: Mapped[datetime | None] = mapped_column(default=None)
    """When the refresh token will expire, e.g. 1 day."""
    id_token: Mapped[str | None] = mapped_column(default=None)
    """The last known ID token received from this provider.

    This is used to perform RP-initiated logouts.
    https://openid.net/specs/openid-connect-rpinitiated-1_0.html

    """

    # Relationships
    user: Mapped[User] = relationship(
        default=None,
        back_populates="openid_identities",
    )


class Location(Base, kw_only=True, repr=False):
    __tablename__ = "location"

    id: Mapped[LocationID] = mapped_column("location_id", primary_key=True, default_factory=uuid7)

    # Required
    user_id: Mapped[UserID] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"),
        default=None,
        index=True,
    )
    display_name: Mapped[str_128]
    formatted_address: Mapped[str_256]
    location_coords: Mapped[Point]

    # Optional
    created_at: Mapped[current_timestamp] = mapped_column(default=None, index=True)

    # Relationships
    user: Mapped[User] = relationship(
        default=None,
        back_populates="locations",
    )


class Notification(Base, kw_only=True, repr=False):
    __tablename__ = "notification"

    id: Mapped[NotificationID] = mapped_column(
        "notification_id",
        primary_key=True,
        default_factory=uuid7,
    )

    # Required
    user_id: Mapped[UserID] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"),
        default=None,
        index=True,
    )
    expires_at: Mapped[datetime]
    is_read: Mapped[bool]
    content_short: Mapped[str_1024]
    content_full: Mapped[str_4096]

    # Optional
    created_at: Mapped[current_timestamp] = mapped_column(default=None)
    email_at: Mapped[datetime | None] = mapped_column(default=None)

    # Relationships
    user: Mapped[User] = relationship(
        default=None,
        back_populates="notifications",
    )
