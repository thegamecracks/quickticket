"""Fixtures for Stripe and payment test helpers."""

import time
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from hmac import new as hmac_new
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
)
from stripe import Event as StripeEvent, Webhook as StripeWebhook
from stripe.checkout import Session

from quickticket.dependencies.stripe import CheckoutSessionParams, StripeGateway, get_stripe_service
from quickticket.models import (
    Event,
    Money,
    Organization,
    Venue,
)

WEBHOOK_TEST_SECRET = "whsec_test_signing_secret"  # noqa: S105

FAKE_API_KEY = "sk_test_stripe_stub"
FAKE_CHECKOUT_SESSION_ID = "cs_test_0001"
FAKE_CHECKOUT_SESSION_URL = "https://checkout.stripe.com/c/pay/test_session"


class StubStripeGateway:
    """A :class:`StripeGateway` double used by payments and webhook route tests.

    Satisfies the gateway protocol structurally, so the fixture's typed
    assignment is the checked seam between this stub and the payments
    feature's Stripe contract. Checkout session creation records the typed
    params, refunds are recorded instead of sent, and webhook signatures are
    still verified with the real SDK against the test signing secret. The
    production ``StripeService`` is not part of this seam; its methods are
    thin forwards around the SDK client, and its param contract is exercised
    through ``to_sdk_params`` when recording.
    """

    def __init__(self) -> None:
        self.sessions_created = 0
        self.created_params: list[Mapping[str, Any]] = []
        self.refunded_payment_intents: list[str] = []
        self.refund_idempotency_keys: list[str | None] = []
        self.checkout_url: str | None = FAKE_CHECKOUT_SESSION_URL

    async def create_checkout_session(self, params: CheckoutSessionParams) -> Session:
        self.sessions_created += 1
        self.created_params.append(params.to_sdk_params())
        return Session.construct_from(
            {
                "id": f"cs_test_{self.sessions_created:04d}",
                "object": "checkout.session",
                "url": self.checkout_url,
            },
            FAKE_API_KEY,
        )

    def construct_event(self, payload: bytes, signature: str | None) -> StripeEvent:
        return StripeWebhook.construct_event(payload, signature, WEBHOOK_TEST_SECRET)

    async def refund_payment_intent(self, payment_intent_id: str, *, idempotency_key: str) -> None:
        self.refunded_payment_intents.append(payment_intent_id)
        self.refund_idempotency_keys.append(idempotency_key)


@pytest.fixture
async def stripe_stub(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> StubStripeGateway:
    """Override the Stripe dependency with this gateway stub."""
    stub = StubStripeGateway()
    # The checked seam: if the stub drifts from the protocol, ty flags this line.
    gateway: StripeGateway = stub
    monkeypatch.setitem(app.dependency_overrides, get_stripe_service, lambda: gateway)
    return stub


def sign_webhook_payload(payload: bytes, secret: str = WEBHOOK_TEST_SECRET) -> str:
    """Produce a Stripe webhook signature header for the given payload."""
    timestamp = int(time.time())
    signed_payload = f"{timestamp}.".encode() + payload
    signature = hmac_new(secret.encode(), signed_payload, sha256).hexdigest()
    return f"t={timestamp},v1={signature}"


def stripe_checkout_event(
    event_type: str,
    session_id: str = FAKE_CHECKOUT_SESSION_ID,
    *,
    payment_status: str = "paid",
    amount_total: int = 2500,
    currency: str = "cad",
    payment_intent: str | None = "pi_test_1",
) -> dict[str, Any]:
    """Build a Stripe webhook event carrying a checkout session object."""
    return {
        "id": f"evt_{session_id}",
        "object": "event",
        "type": event_type,
        "data": {
            "object": {
                "id": session_id,
                "object": "checkout.session",
                "payment_status": payment_status,
                "amount_total": amount_total,
                "currency": currency,
                "payment_intent": payment_intent,
            },
        },
    }


async def create_paid_event(
    make_session: async_sessionmaker[AsyncSession],
    *,
    amount: int = 2500,
    max_attendees: int = 10,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
) -> Event:
    """Create a standalone paid event that any user may buy tickets for."""
    now = datetime.now(UTC)
    starts_at = now + timedelta(days=1) if starts_at is None else starts_at
    ends_at = starts_at + timedelta(hours=4) if ends_at is None else ends_at

    async with make_session.begin() as session:
        organization = Organization(display_name="Payments Test Organization")
        venue = Venue(
            organization_id=organization.id,
            display_name="Payments Test Venue",
            description="A venue for payment tests.",
            category="Music",
            location_name="Payments Test Hall",
        )
        event = Event(
            display_name="Payments Test Event",
            description="An event with paid tickets.",
            venue_id=venue.id,
            starts_at=starts_at,
            ends_at=ends_at,
            category="Music",
            ticket_price=Money(amount=amount, currency="CAD"),
            max_attendees=max_attendees,
        )
        session.add_all([organization, venue, event])

    # Expired ORM objects keep their attributes (expire_on_commit=False)
    return event
