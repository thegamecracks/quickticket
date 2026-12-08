"""SQLAlchemy model for purchase orders."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING
from uuid import uuid7

from sqlalchemy import CheckConstraint, Enum, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from quickticket.models.base import Base
from quickticket.models.money import Money
from quickticket.models.types import (
    EventID,
    PurchaseOrderID,
    UserID,
    current_timestamp,
)

if TYPE_CHECKING:
    from quickticket.models.events import Event
    from quickticket.models.tickets import Ticket
    from quickticket.models.users import User

__all__ = ("PurchaseOrder", "PurchaseOrderStatus")


class PurchaseOrderStatus(StrEnum):
    """The fulfillment status of a purchase order."""

    PENDING = "pending"
    """The checkout session is awaiting payment."""

    COMPLETED = "completed"
    """Payment succeeded and the order's tickets were issued."""

    FAILED = "failed"
    """Payment failed or the order could not be fulfilled."""

    EXPIRED = "expired"
    """The checkout session expired before payment completed."""


class PurchaseOrder(Base, kw_only=True, repr=False):
    __tablename__ = "purchase_order"
    __table_args__ = (CheckConstraint("quantity > 0", "quantity_positive"),)

    id: Mapped[PurchaseOrderID] = mapped_column(
        "purchase_order_id",
        primary_key=True,
        default_factory=uuid7,
    )

    # Required
    event_id: Mapped[EventID] = mapped_column(
        ForeignKey("event.event_id", ondelete="CASCADE"),
        default=None,
        index=True,
    )
    user_id: Mapped[UserID] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"),
        default=None,
        index=True,
    )
    quantity: Mapped[int]
    """The number of tickets the order reserves; must be positive."""
    amount_total: Mapped[Money]
    """The total amount charged for the order in the event's currency."""
    status: Mapped[PurchaseOrderStatus] = mapped_column(
        Enum(
            PurchaseOrderStatus,
            native_enum=False,
            length=16,
            values_callable=lambda status: [member.value for member in status],
        ),
        default=PurchaseOrderStatus.PENDING,
        server_default="pending",
    )

    # Optional
    stripe_session_id: Mapped[str | None] = mapped_column(unique=True, default=None)
    """The Stripe checkout session that fulfills this order, if any."""
    payment_intent_id: Mapped[str | None] = mapped_column(default=None)
    """The Stripe payment intent that paid for this order, if any."""
    created_at: Mapped[current_timestamp] = mapped_column(default=None, index=True)
    completed_at: Mapped[datetime | None] = mapped_column(default=None)

    # Relationships
    event: Mapped[Event] = relationship(
        default=None,
        back_populates="purchase_orders",
    )
    user: Mapped[User] = relationship(
        default=None,
        back_populates="purchase_orders",
    )
    tickets: Mapped[list[Ticket]] = relationship(
        default_factory=list,
        back_populates="purchase_order",
        passive_deletes=True,
    )
