"""Stripe API service and dependency provider."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Annotated, Literal, Protocol, cast

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from stripe import StripeClient, Webhook as StripeWebhook

from quickticket.dependencies.state import SettingsDep, StateDep
from quickticket.settings import StripeSettings

if TYPE_CHECKING:
    from stripe import Event
    from stripe.checkout import Session
    from stripe.params.checkout import SessionCreateParams

__all__ = (
    "CheckoutSessionLineItem",
    "CheckoutSessionParams",
    "CheckoutSessionPriceData",
    "CheckoutSessionProductData",
    "StripeGateway",
    "StripeService",
    "StripeServiceDep",
    "get_stripe_service",
)

log = logging.getLogger(__name__)


class StripeGateway(Protocol):
    """What the payments feature needs from Stripe, as an interface.

    :class:`StripeService` is the production implementation; it satisfies this
    protocol structurally, without inheriting from it. Tests substitute stubs
    that satisfy it the same way, which keeps them decoupled from
    :class:`stripe.StripeClient` and checked against this contract at the two
    seams: :func:`get_stripe_service`'s return type, and the test fixture's
    assignment.
    """

    async def create_checkout_session(self, params: CheckoutSessionParams) -> Session:
        """Create a checkout session for the given typed parameters."""
        ...

    def construct_event(self, payload: bytes, signature: str | None) -> Event:
        """Verify a webhook signature and parse the event, or raise."""
        ...

    async def refund_payment_intent(self, payment_intent_id: str, *, idempotency_key: str) -> None:
        """Refund a captured payment intent in full."""
        ...


class CheckoutSessionProductData(BaseModel):
    """The event, as Stripe renders the product on the checkout page."""

    model_config = ConfigDict(extra="forbid")

    name: str
    description: str


class CheckoutSessionPriceData(BaseModel):
    """The per-ticket price in the currency's smallest unit (e.g. cents)."""

    model_config = ConfigDict(extra="forbid")

    currency: str
    """Three-letter ISO code, lowercase as Stripe requires."""

    unit_amount: int
    product_data: CheckoutSessionProductData


class CheckoutSessionLineItem(BaseModel):
    """One purchasable line of a checkout session."""

    model_config = ConfigDict(extra="forbid")

    quantity: int
    price_data: CheckoutSessionPriceData


class CheckoutSessionParams(BaseModel):
    """Parameters for creating a payment-mode Stripe checkout session.

    The typed contract between the checkout builder and Stripe's session
    creation API; :meth:`StripeService.create_checkout_session` is the single
    place that serializes it to the wire format with ``model_dump(mode="json")``.

    https://docs.stripe.com/api/checkout/sessions/create
    """

    model_config = ConfigDict(extra="forbid")

    mode: Literal["payment"]
    line_items: Annotated[list[CheckoutSessionLineItem], Field(min_length=1)]
    success_url: str
    cancel_url: str
    client_reference_id: str
    """Mirrors the purchase order ID, echoed back on Stripe dashboard records."""

    customer_email: str | None = None
    metadata: dict[str, str]
    """Purchase order, event, and user IDs for webhook fulfillment dispatch."""

    expires_at: int
    """Unix timestamp after which Stripe expires the unpaid session."""

    def to_sdk_params(self) -> SessionCreateParams:
        """Serialize to the wire format the Stripe SDK's ``create`` accepts.

        The SDK 17 annotations narrow ``params`` to its ``SessionCreateParams``
        TypedDict, while ``create`` serializes any mapping at runtime; this is
        the one documented conversion from the validated model to that type.
        """
        return cast("SessionCreateParams", self.model_dump(mode="json"))


class StripeService:
    """Server-side Stripe operations used by the payments and webhook routes.

    Wraps a :class:`stripe.StripeClient` instance instead of the deprecated
    global ``stripe.api_key`` pattern, and verifies webhook signatures with
    the configured signing secret.
    """

    def __init__(self, *, client: StripeClient, webhook_secret: str | None) -> None:
        self._client = client
        self._webhook_secret = webhook_secret

    async def create_checkout_session(self, params: CheckoutSessionParams) -> Session:
        """Create a Stripe checkout session from the given parameters.

        The only place the typed params cross into the SDK's untyped world:
        ``mode="json"`` guarantees JSON-compatible primitives reach Stripe.

        See https://docs.stripe.com/api/checkout/sessions/create
        """
        return await self._client.v1.checkout.sessions.create_async(
            params.to_sdk_params(),
        )

    def construct_event(self, payload: bytes, signature: str | None) -> Event:
        """Verify a webhook payload's signature and parse its event.

        Raises :class:`ValueError` if the signature is missing or invalid.
        See https://docs.stripe.com/webhooks#verify-events
        """
        if self._webhook_secret is None:
            raise ValueError("Stripe webhook secret is not configured")
        if signature is None:
            raise ValueError("Missing stripe-signature header")
        return StripeWebhook.construct_event(payload, signature, self._webhook_secret)

    async def refund_payment_intent(self, payment_intent_id: str, *, idempotency_key: str) -> None:
        """Refund a captured payment intent in full.

        Used when a paid order can no longer be fulfilled. The idempotency
        key makes webhook-driven retries safe: a retried failure path cannot
        double-refund the same payment.
        """
        await self._client.v1.refunds.create_async(
            {"payment_intent": payment_intent_id},
            {"idempotency_key": idempotency_key},
        )


async def get_stripe_service(state: StateDep, settings: SettingsDep) -> StripeGateway:
    """Return the app-wide Stripe service, creating it on first use.

    The service wraps a :class:`stripe.StripeClient` whose connection pool
    is worth reusing, so it is cached on the app state rather than rebuilt
    per request.
    """
    service = cast(StripeGateway | None, getattr(state, "stripe_service", None))
    if service is not None:
        return service

    stripe: StripeSettings | None = settings.stripe
    if stripe is None:
        raise HTTPException(503, "Stripe payments are not configured")
    service = StripeService(
        client=StripeClient(stripe.api_key.get_secret_value()),
        webhook_secret=(
            stripe.webhook_secret.get_secret_value() if stripe.webhook_secret is not None else None
        ),
    )
    state.stripe_service = service
    return service


StripeServiceDep = Annotated[StripeGateway, Depends(get_stripe_service)]
