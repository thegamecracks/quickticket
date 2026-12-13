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
from quickticket.dependencies.tasks import TaskDispatcherDep
from quickticket.payments import handle_checkout_session_event

router = APIRouter(tags=["Webhooks"])
log = logging.getLogger(__name__)


@router.post("/stripe")
async def stripe_webhook(
    request: Request,
    session: AsyncSessionDep,
    stripe: StripeServiceDep,
    dispatcher: TaskDispatcherDep,
) -> JSONResponse:
    """Receive Stripe webhook events and fulfill purchase orders.

    Fulfillment runs here rather than on the checkout success page because
    buyers are not guaranteed to return after paying. The route's job is
    transport only: verify the signature, normalize the SDK event, and hand
    ``checkout.session.*`` events to the payments layer, which owns the
    event-type dispatch. Receipt emails are queued on the dispatcher, so they
    leave once this request's transaction has committed.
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

    # The namespace check is ownership, not dispatch: everything under
    # checkout.session.* belongs to purchase orders, and only the payments
    # layer knows what each type means.
    if event_type.startswith("checkout.session."):
        await handle_checkout_session_event(
            session,
            stripe,
            dispatcher,
            event_type,
            checkout_session,
        )

    return JSONResponse({"received": True})
