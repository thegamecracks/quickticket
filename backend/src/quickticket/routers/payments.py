"""Routes for purchasing tickets through Stripe Checkout."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from starlette.status import HTTP_201_CREATED

from quickticket.dependencies.auth import RequiredUserDep
from quickticket.dependencies.auth.redirects import RedirectUriDep
from quickticket.dependencies.db import AsyncSessionDep
from quickticket.dependencies.http_cache import CacheControlDep
from quickticket.dependencies.stripe import StripeServiceDep
from quickticket.errors import ORMEntityNotFound
from quickticket.models import (
    Event,
    EventID,
    Money,
    PurchaseOrder,
    PurchaseOrderID,
    PurchaseOrderStatus,
)
from quickticket.payments import (
    build_checkout_session_params,
    count_event_tickets,
    get_event_for_checkout,
    sum_pending_quantities,
)

router = APIRouter(tags=["Payments"])
log = logging.getLogger(__name__)

MAX_TICKETS_PER_ORDER = 99
"""Mirrors MAX_TICKETS_PER_ORDER in frontend/src/features/events/EventDetailPage.tsx;
the backend enforces the authoritative limit."""


class CheckoutCreate(BaseModel):
    """A request to begin purchasing tickets for an event."""

    model_config = ConfigDict(extra="forbid")

    quantity: Annotated[int, Field(ge=1, le=MAX_TICKETS_PER_ORDER)]


class CheckoutCreated(BaseModel):
    """A created checkout session awaiting the buyer's payment."""

    model_config = ConfigDict(extra="forbid")

    order_id: PurchaseOrderID
    url: str
    """The Stripe-hosted checkout page to redirect the buyer to."""


class PurchaseOrderRead(BaseModel):
    """A purchase order and its fulfillment status."""

    model_config = ConfigDict(extra="forbid")

    id: PurchaseOrderID
    event_id: EventID
    quantity: int
    amount_total: Money
    status: PurchaseOrderStatus
    created_at: AwareDatetime
    completed_at: AwareDatetime | None = None


@router.post(
    "/events/{event_id}/checkout",
    response_model=CheckoutCreated,
    status_code=HTTP_201_CREATED,
)
async def create_checkout(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    stripe: StripeServiceDep,
    event_id: EventID,
    checkout: CheckoutCreate,
    request: Request,
    response: Response,
    redirect_uri: RedirectUriDep,
) -> CheckoutCreated:
    """Begin a checkout session for purchasing tickets to an event."""
    event = await get_event_for_checkout(session, event_id)
    if event is None:
        raise ORMEntityNotFound(Event, event_id)

    now = datetime.now(UTC)
    if event.ends_at <= now:
        raise HTTPException(409, "Event has already ended")

    tickets = await count_event_tickets(session, event.id)
    reserved = await sum_pending_quantities(session, event.id, now=now)
    available = event.max_attendees - tickets - reserved
    if checkout.quantity > available:
        raise HTTPException(
            409,
            f"Only {available} ticket(s) of {event.max_attendees} are available",
        )

    order = PurchaseOrder(
        event_id=event.id,
        user_id=user.id,
        quantity=checkout.quantity,
        amount_total=Money(
            amount=event.ticket_price.amount * checkout.quantity,
            currency=event.ticket_price.currency,
        ),
    )
    session.add(order)
    await session.flush()

    # The buyer may abandon the session, so its order only reserves capacity
    # until the session's expiry (see payments.CHECKOUT_SESSION_EXPIRY).
    frontend_base = str(redirect_uri).rstrip("/")
    params = build_checkout_session_params(
        event=event,
        order=order,
        user=user,
        success_url=f"{frontend_base}/checkout/success?order_id={order.id}&event_id={event.id}",
        cancel_url=f"{frontend_base}/events/{event.id}?checkout=canceled",
    )
    stripe_session = await stripe.create_checkout_session(params)
    order.stripe_session_id = stripe_session.id
    await session.flush()
    log.info("Order %s is pending payment via session %s", order.id, stripe_session.id)

    response.headers["Location"] = str(
        request.url_for("get_purchase_order", event_id=event.id, order_id=order.id),
    )
    if stripe_session.url is None:
        # The SDK types checkout URLs as optional; payment-mode sessions always
        # have one, but a None guard keeps the response contract honest.
        log.error("Stripe session %s returned no checkout URL", stripe_session.id)
        raise HTTPException(502, "Stripe did not return a checkout URL")
    return CheckoutCreated(order_id=order.id, url=stripe_session.url)


@router.get("/events/{event_id}/purchase-orders/{order_id}", response_model=PurchaseOrderRead)
async def get_purchase_order(
    user: RequiredUserDep,
    session: AsyncSessionDep,
    cache: CacheControlDep,
    event_id: EventID,
    order_id: UUID,
) -> PurchaseOrder:
    """Get a purchase order owned by the current user for the given event.

    The frontend's checkout success page polls this to confirm that the
    webhook fulfilled the order and issued its tickets. Orders outside the
    caller's reach 404 rather than 403, so the response does not reveal
    whether a purchase order exists; an order paired with the wrong event in
    the path is likewise a plain 404.
    """
    cache.no_store()
    order = await session.get(PurchaseOrder, order_id)
    if order is None:
        raise ORMEntityNotFound(PurchaseOrder, order_id)
    if order.event_id != event_id or order.user_id != user.id:
        raise HTTPException(404, "Not found")
    return order
