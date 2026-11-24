"""Checkout session and purchase order business logic."""

from __future__ import annotations

import logging
import secrets
import string
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from quickticket.models import (
    Event,
    EventID,
    Money,
    PurchaseOrder,
    PurchaseOrderStatus,
    Ticket,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from quickticket.dependencies.stripe import StripeService
    from quickticket.models import User

__all__ = (
    "CHECKOUT_SESSION_EXPIRY",
    "INTEGRATION_IDENTIFIER",
    "build_checkout_session_params",
    "complete_purchase_order",
    "count_event_tickets",
    "fail_purchase_order",
    "get_event_for_checkout",
    "sum_pending_quantities",
)

log = logging.getLogger(__name__)

CHECKOUT_SESSION_EXPIRY = 30 * 60
"""Seconds until a Stripe checkout session expires; 30 minutes is Stripe's minimum."""

# Tags checkout sessions in the Stripe dashboard for flow tracking; the suffix
# of 8 random letters distinguishes this deployment's checkout flow.
# https://docs.stripe.com/api/checkout/sessions/create#create_checkout_session-integration_identifier
INTEGRATION_IDENTIFIER = "quickticket-web-" + "".join(
    secrets.choice(string.ascii_lowercase) for _ in range(8)
)


async def get_event_for_checkout(session: AsyncSession, event_id: EventID) -> Event | None:
    """Fetch an event for a purchase, locking its row against concurrent buyers.

    The lock is honored on PostgreSQL (the primary database) and is a no-op on
    SQLite, which serializes writers anyway.
    """
    return (
        await session.execute(
            select(Event).where(Event.id == event_id).with_for_update(),
        )
    ).scalar_one_or_none()


async def count_event_tickets(session: AsyncSession, event_id: EventID) -> int:
    """Count the tickets already issued for an event."""
    return (
        await session.execute(
            select(func.count()).select_from(Ticket).where(Ticket.event_id == event_id),
        )
    ).scalar_one()


async def sum_pending_quantities(session: AsyncSession, event_id: EventID) -> int:
    """Sum the quantities of pending orders reserving capacity for an event.

    Pending orders reserve capacity while their checkout session awaits
    payment; completed orders are counted through their issued tickets.
    """
    stmt = (
        select(func.coalesce(func.sum(PurchaseOrder.quantity), 0))
        .where(PurchaseOrder.event_id == event_id)
        .where(PurchaseOrder.status == PurchaseOrderStatus.PENDING)
    )
    return (await session.execute(stmt)).scalar_one()


def build_checkout_session_params(
    *,
    event: Event,
    order: PurchaseOrder,
    user: User,
    success_url: str,
    cancel_url: str,
) -> dict[str, Any]:
    """Build the parameters for a Stripe payment-mode checkout session.

    ``payment_method_types`` is deliberately omitted so Stripe can use dynamic
    payment methods and show each buyer the most relevant eligible methods.

    https://docs.stripe.com/api/checkout/sessions/create
    """
    return {
        "mode": "payment",
        "line_items": [
            {
                "quantity": order.quantity,
                "price_data": {
                    "currency": event.ticket_price.currency.value.lower(),
                    "unit_amount": event.ticket_price.amount,
                    "product_data": {
                        "name": event.display_name,
                        "description": event.description,
                    },
                },
            },
        ],
        "success_url": success_url,
        "cancel_url": cancel_url,
        "client_reference_id": str(order.id),
        "customer_email": user.email,
        "metadata": {
            "purchase_order_id": str(order.id),
            "event_id": str(event.id),
        },
        "expires_at": int(datetime.now(UTC).timestamp()) + CHECKOUT_SESSION_EXPIRY,
        "integration_identifier": INTEGRATION_IDENTIFIER,
    }


async def complete_purchase_order(
    session: AsyncSession,
    stripe: StripeService,
    checkout_session: Mapping[str, Any],
) -> PurchaseOrder | None:
    """Fulfill a purchase order after its Stripe checkout session was paid.

    Idempotent: replays of the same webhook event find the order in a
    non-pending state and return without issuing tickets again. Returns the
    order if one matched the session, otherwise ``None``.
    """
    order = await _get_order_by_session_id(session, checkout_session["id"])
    if order is None:
        log.warning("No purchase order found for checkout session %s", checkout_session["id"])
        return None
    if order.status != PurchaseOrderStatus.PENDING:
        return order

    order.payment_intent_id = checkout_session.get("payment_intent")
    await session.flush()

    amount_total = checkout_session.get("amount_total")
    currency = checkout_session.get("currency")
    if (
        not isinstance(amount_total, int)
        or not isinstance(currency, str)
        or amount_total != order.amount_total.amount
        or currency.upper() != order.amount_total.currency.value
    ):
        log.error(
            "Checkout session %s paid %s %s but order %s expected %s; "
            "marking the order as failed and refunding",
            checkout_session["id"],
            amount_total,
            currency,
            order.id,
            order.amount_total,
        )
        await _fail_and_refund(session, stripe, order)
        return order

    event = await get_event_for_checkout(session, order.event_id)
    assert event is not None  # foreign key guarantees the event exists
    tickets = await count_event_tickets(session, event.id)
    # Capacity here counts only issued tickets, not other pending orders: a
    # paid order outranks unpaid reservations, and a later-paid order that no
    # longer fits is the one refunded below.
    if tickets + order.quantity > event.max_attendees:
        log.error(
            "Order %s paid but event %s is at capacity; marking the order as failed and refunding",
            order.id,
            event.id,
        )
        await _fail_and_refund(session, stripe, order)
        return order

    paid_cost = Money(amount=amount_total // order.quantity, currency=currency.upper())
    for _ in range(order.quantity):
        session.add(
            Ticket(
                event_id=order.event_id,
                user_id=order.user_id,
                paid_cost=paid_cost,
                order_id=order.id,
            ),
        )

    order.status = PurchaseOrderStatus.COMPLETED
    order.completed_at = datetime.now(UTC)
    await session.flush()
    log.info("Order %s completed with %d ticket(s)", order.id, order.quantity)
    return order


async def fail_purchase_order(
    session: AsyncSession,
    stripe_session_id: str,
    status: PurchaseOrderStatus,
) -> PurchaseOrder | None:
    """Mark a pending order as failed or expired, releasing its reservation.

    Idempotent: orders in any non-pending state are left untouched. The status
    must be a terminal one (``FAILED`` or ``EXPIRED``).
    """
    assert status in (PurchaseOrderStatus.FAILED, PurchaseOrderStatus.EXPIRED)
    order = await _get_order_by_session_id(session, stripe_session_id)
    if order is None or order.status != PurchaseOrderStatus.PENDING:
        return order

    order.status = status
    await session.flush()
    log.info("Order %s marked as %s", order.id, status.value)
    return order


async def _get_order_by_session_id(
    session: AsyncSession,
    stripe_session_id: str,
) -> PurchaseOrder | None:
    return (
        await session.execute(
            select(PurchaseOrder)
            .where(PurchaseOrder.stripe_session_id == stripe_session_id)
            .with_for_update(),
        )
    ).scalar_one_or_none()


async def _fail_and_refund(
    session: AsyncSession,
    stripe: StripeService,
    order: PurchaseOrder,
) -> None:
    order.status = PurchaseOrderStatus.FAILED
    await session.flush()
    if order.payment_intent_id:
        await stripe.refund_payment_intent(order.payment_intent_id)
