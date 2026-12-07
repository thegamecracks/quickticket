"""SQLAlchemy model for tickets."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import uuid7

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from quickticket.models.base import Base
from quickticket.models.money import Money
from quickticket.models.types import (
    EventID,
    PurchaseOrderID,
    TicketID,
    UserID,
    current_timestamp,
)
from quickticket.models.users import User

if TYPE_CHECKING:
    from quickticket.models.events import Event
    from quickticket.models.purchase_orders import PurchaseOrder

__all__ = ("Ticket",)


class Ticket(Base, kw_only=True, repr=False):
    __tablename__ = "ticket"

    id: Mapped[TicketID] = mapped_column("ticket_id", primary_key=True, default_factory=uuid7)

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
    paid_cost: Mapped[Money]
    """What this ticket cost the attendee, which need not match the event's
    current ticket price. Tickets of one purchase order together add up to the
    order's total."""

    # Optional
    order_id: Mapped[PurchaseOrderID | None] = mapped_column(
        ForeignKey("purchase_order.purchase_order_id", ondelete="SET NULL"),
        default=None,
        index=True,
    )
    created_at: Mapped[current_timestamp] = mapped_column(default=None, index=True)
    checked_in_at: Mapped[datetime | None] = mapped_column(default=None)

    # Relationships
    event: Mapped[Event] = relationship(
        default=None,
        back_populates="tickets",
    )
    user: Mapped[User] = relationship(
        default=None,
        back_populates="tickets",
    )
    purchase_order: Mapped[PurchaseOrder | None] = relationship(
        default=None,
        back_populates="tickets",
    )
