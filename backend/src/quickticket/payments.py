"""Checkout session and purchase order business logic."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from quickticket.dependencies.stripe import (
    CheckoutSessionLineItem,
    CheckoutSessionParams,
    CheckoutSessionPriceData,
    CheckoutSessionProductData,
)
from quickticket.models import (
    Event,
    EventID,
    Money,
    PurchaseOrder,
    PurchaseOrderStatus,
    Ticket,
)
from quickticket.tasks.tickets import send_ticket_receipt

if TYPE_CHECKING:
    from collections.abc import Mapping

    from quickticket.dependencies.stripe import StripeGateway
    from quickticket.dependencies.tasks import TaskDispatcher
    from quickticket.models import User

__all__ = (
    "CHECKOUT_SESSION_EXPIRY",
    "build_checkout_session_params",
    "complete_purchase_order",
    "count_event_capacity",
    "fail_purchase_order",
    "get_event_for_checkout",
    "handle_checkout_session_event",
)

log = logging.getLogger(__name__)

CHECKOUT_SESSION_EXPIRY = 30 * 60
"""Seconds until a Stripe checkout session expires; 30 minutes is Stripe's minimum."""


async def get_event_for_checkout(session: AsyncSession, event_id: EventID) -> Event | None:
    """Fetch an event for a purchase, locking its row against concurrent buyers.

    The lock is honored on PostgreSQL (the primary database) and is a no-op on
    SQLite, which serializes writers anyway.
    """
    query = select(Event).where(Event.id == event_id).with_for_update()
    return await session.scalar(query)


async def count_event_capacity(
    session: AsyncSession,
    event_id: EventID,
    *,
    now: datetime,
) -> tuple[int, int]:
    """Count an event's issued tickets and the capacity pending orders reserve.

    Both halves are read in one statement because a buyer's availability needs
    both, and only the checkout route can use the reservation: a paid order
    outranks unpaid ones, so a webhook fulfilling an order counts the issued
    tickets alone.

    Pending orders reserve capacity while their checkout session awaits
    payment; completed orders are counted through their issued tickets. Orders
    older than the session expiry stop counting even if their expiry webhook
    was never delivered, so a lost webhook cannot permanently shrink the
    event's availability.

    :param session: The session used to read the counts.
    :param event_id: The ID of the event to count for.
    :param now: The current time, used to expire stale reservations.
    :returns: The issued ticket count, then the capacity pending orders reserve.
    """
    tickets = (
        select(func.count())
        .select_from(Ticket)
        .where(Ticket.event_id == event_id)
        .scalar_subquery()
    )
    reserved = (
        select(func.coalesce(func.sum(PurchaseOrder.quantity), 0))
        .where(
            PurchaseOrder.event_id == event_id,
            PurchaseOrder.status == PurchaseOrderStatus.PENDING,
            PurchaseOrder.created_at > now - timedelta(seconds=CHECKOUT_SESSION_EXPIRY),
        )
        .scalar_subquery()
    )
    result = await session.execute(select(tickets, reserved))
    return result.one()


def build_checkout_session_params(
    *,
    event: Event,
    order: PurchaseOrder,
    user: User,
    success_url: str,
    cancel_url: str,
) -> CheckoutSessionParams:
    """Build the parameters for a Stripe payment-mode checkout session.

    ``payment_method_types`` is deliberately omitted so Stripe can use dynamic
    payment methods and show each buyer the most relevant eligible methods.

    https://docs.stripe.com/api/checkout/sessions/create
    """
    return CheckoutSessionParams(
        mode="payment",
        line_items=[
            CheckoutSessionLineItem(
                quantity=order.quantity,
                price_data=CheckoutSessionPriceData(
                    currency=event.ticket_price.currency.value.lower(),
                    unit_amount=event.ticket_price.amount,
                    product_data=CheckoutSessionProductData(
                        name=event.display_name,
                        description=event.description,
                    ),
                ),
            ),
        ],
        success_url=success_url,
        cancel_url=cancel_url,
        client_reference_id=str(order.id),
        customer_email=user.email,
        metadata={
            "purchase_order_id": str(order.id),
            "event_id": str(event.id),
            "user_id": str(user.id),
        },
        expires_at=int(datetime.now(UTC).timestamp()) + CHECKOUT_SESSION_EXPIRY,
    )


async def complete_purchase_order(
    session: AsyncSession,
    stripe: StripeGateway,
    dispatcher: TaskDispatcher,
    checkout_session: Mapping[str, Any],
) -> PurchaseOrder | None:
    """Fulfill a purchase order after its Stripe checkout session was paid.

    Idempotent: replays of the same webhook event find the order in a
    non-pending state and return without issuing tickets again. Returns the
    order if one matched the session, otherwise ``None``.

    Every issued ticket is queued for a receipt email. The dispatcher hands the
    tasks to the queue once the request's transaction has committed, so a
    receipt never describes a ticket the rollback removed.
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
    tickets, _ = await count_event_capacity(session, event.id, now=datetime.now(UTC))
    # The reservation is ignored here: capacity counts only issued tickets, not
    # other pending orders. A paid order outranks unpaid reservations, and a
    # later-paid order that no longer fits is the one refunded below.
    if tickets + order.quantity > event.max_attendees:
        log.error(
            "Order %s paid but event %s is at capacity; marking the order as failed and refunding",
            order.id,
            event.id,
        )
        await _fail_and_refund(session, stripe, order)
        return order

    # The buyer is charged the order total, so the tickets must add up to it
    # exactly. A total that does not divide by the quantity (discounts, taxes)
    # leaves a remainder of up to quantity-1 cents, spread one cent across the
    # first tickets rather than discarded: the largest remainder method, which
    # keeps per-ticket refunds and revenue summing to the charge. See
    # docs/architecture/backend.md#payments-and-purchase-orders.
    base_cost, remainder = divmod(amount_total, order.quantity)
    for index in range(order.quantity):
        ticket = Ticket(
            event_id=order.event_id,
            user_id=order.user_id,
            paid_cost=Money(
                amount=base_cost + (1 if index < remainder else 0),
                currency=currency.upper(),
            ),
            order_id=order.id,
        )
        session.add(ticket)
        dispatcher.on_success(send_ticket_receipt(ticket.id))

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


_COMPLETE_CHECKOUT_EVENT_TYPES = frozenset(
    {
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
    },
)

_FAIL_CHECKOUT_EVENT_STATUSES: Mapping[str, PurchaseOrderStatus] = {
    "checkout.session.async_payment_failed": PurchaseOrderStatus.FAILED,
    "checkout.session.expired": PurchaseOrderStatus.EXPIRED,
}


async def handle_checkout_session_event(
    session: AsyncSession,
    stripe: StripeGateway,
    dispatcher: TaskDispatcher,
    event_type: str,
    checkout_session: Mapping[str, Any],
) -> None:
    """Apply a ``checkout.session.*`` webhook event to its purchase order.

    The event-type dispatch table for purchase orders; the webhook route
    verifies signatures and delegates here. Unknown event types are ignored:
    the endpoint receives every event on the Stripe account, most of which
    purchase orders do not care about. Both handlers resolve their order via
    the checkout session ID, so the Stripe payload's metadata is only a
    dashboard breadcrumb, never the join key.
    """
    if event_type in _COMPLETE_CHECKOUT_EVENT_TYPES:
        # A completed session can still be unpaid for delayed-notification
        # payment methods; wait for its async success event instead.
        if checkout_session.get("payment_status") != "unpaid":
            await complete_purchase_order(session, stripe, dispatcher, checkout_session)
    elif status := _FAIL_CHECKOUT_EVENT_STATUSES.get(event_type):
        await fail_purchase_order(session, checkout_session["id"], status)


async def _get_order_by_session_id(
    session: AsyncSession,
    stripe_session_id: str,
) -> PurchaseOrder | None:
    query = (
        select(PurchaseOrder)
        .where(PurchaseOrder.stripe_session_id == stripe_session_id)
        .with_for_update()
    )
    return await session.scalar(query)


async def _fail_and_refund(
    session: AsyncSession,
    stripe: StripeGateway,
    order: PurchaseOrder,
) -> None:
    order.status = PurchaseOrderStatus.FAILED
    await session.flush()
    if order.payment_intent_id:
        await stripe.refund_payment_intent(
            order.payment_intent_id,
            idempotency_key=f"refund-{order.id}",
        )
