"""Routes for receiving Stripe webhook events."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.status import HTTP_400_BAD_REQUEST
from stripe import StripeError

from quickticket.dependencies.db import AsyncSessionDep
from quickticket.dependencies.stripe import StripeServiceDep
from quickticket.models import PurchaseOrderStatus
from quickticket.payments import complete_purchase_order, fail_purchase_order

router = APIRouter(tags=["Webhooks"])
log = logging.getLogger(__name__)


@router.post("/stripe")
async def stripe_webhook(
    request: Request,
    session: AsyncSessionDep,
    stripe: StripeServiceDep,
) -> JSONResponse:
    """Receive Stripe webhook events and fulfill purchase orders.

    Fulfillment runs here rather than on the checkout success page because
    buyers are not guaranteed to return after paying. Both
    ``checkout.session.completed`` and ``checkout.session.async_payment_succeeded``
    are handled, gated on the session's payment status, so delayed-notification
    payment methods are fulfilled only once their payment actually succeeds.
    """
    payload = await request.body()
    signature = request.headers.get("stripe-signature")
    try:
        event = stripe.construct_event(payload, signature)
    except (StripeError, ValueError) as exc:
        log.warning("Rejected Stripe webhook: %s", exc)
        raise HTTPException(HTTP_400_BAD_REQUEST, "Invalid Stripe webhook") from exc

    event_type: str = event["type"]
    # The SDK's event objects are not dicts; convert once so downstream
    # handlers can use plain mapping access.
    checkout_session: dict[str, Any] = event["data"]["object"].to_dict()

    if event_type in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
        # A completed session can still be unpaid for delayed-notification
        # payment methods; wait for its async success event instead.
        if checkout_session.get("payment_status") != "unpaid":
            await complete_purchase_order(session, stripe, checkout_session)
    elif event_type == "checkout.session.async_payment_failed":
        await fail_purchase_order(session, checkout_session["id"], PurchaseOrderStatus.FAILED)
    elif event_type == "checkout.session.expired":
        await fail_purchase_order(session, checkout_session["id"], PurchaseOrderStatus.EXPIRED)

    return JSONResponse({"received": True})
