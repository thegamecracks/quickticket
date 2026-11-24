"""Stripe API service and dependency provider."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING, Annotated, Any, cast

from fastapi import Depends, HTTPException
from stripe import StripeClient, Webhook as StripeWebhook

from quickticket.dependencies.state import SettingsDep
from quickticket.settings import StripeSettings

if TYPE_CHECKING:
    from stripe.params.checkout import SessionCreateParams

__all__ = (
    "StripeService",
    "StripeServiceDep",
    "get_stripe_service",
)

log = logging.getLogger(__name__)


class StripeService:
    """Server-side Stripe operations used by the payments and webhook routes.

    Wraps a :class:`stripe.StripeClient` instance instead of the deprecated
    global ``stripe.api_key`` pattern, and verifies webhook signatures with
    the configured signing secret.
    """

    def __init__(self, *, client: StripeClient, webhook_secret: str | None) -> None:
        self._client = client
        self._webhook_secret = webhook_secret

    async def create_checkout_session(self, params: Mapping[str, Any]) -> Any:
        """Create a Stripe checkout session from the given parameters.

        See https://docs.stripe.com/api/checkout/sessions/create
        """
        return await self._client.v1.checkout.sessions.create_async(
            cast("SessionCreateParams", dict(params)),
        )

    def construct_event(self, payload: bytes, signature: str | None) -> Any:
        """Verify a webhook payload's signature and parse its event.

        Raises :class:`ValueError` if the signature is missing or invalid.
        See https://docs.stripe.com/webhooks#verify-events
        """
        if self._webhook_secret is None:
            raise ValueError("Stripe webhook secret is not configured")
        if signature is None:
            raise ValueError("Missing stripe-signature header")
        return StripeWebhook.construct_event(payload, signature, self._webhook_secret)

    async def refund_payment_intent(self, payment_intent_id: str) -> None:
        """Refund a captured payment intent in full.

        Used when a paid order can no longer be fulfilled.
        """
        await self._client.v1.refunds.create_async({"payment_intent": payment_intent_id})


async def get_stripe_service(settings: SettingsDep) -> StripeService:
    stripe: StripeSettings | None = settings.stripe
    if stripe is None:
        raise HTTPException(503, "Stripe payments are not configured")
    return StripeService(
        client=StripeClient(stripe.api_key.get_secret_value()),
        webhook_secret=(
            stripe.webhook_secret.get_secret_value() if stripe.webhook_secret is not None else None
        ),
    )


StripeServiceDep = Annotated[StripeService, Depends(get_stripe_service)]
