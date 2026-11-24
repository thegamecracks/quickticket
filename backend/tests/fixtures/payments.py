"""Fixtures for Stripe and payment test helpers."""

import time
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from hmac import new as hmac_new
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
)

from quickticket.dependencies.stripe import StripeService, get_stripe_service
from quickticket.models import (
    Event,
    Money,
    Organization,
    Venue,
)

WEBHOOK_TEST_SECRET = "whsec_test_signing_secret"  # noqa: S105

FAKE_CHECKOUT_SESSION_ID = "cs_test_0001"
FAKE_CHECKOUT_SESSION_URL = "https://checkout.stripe.com/c/pay/test_session"


class FakeStripeService(StripeService):
    """A Stripe service double used by payments and webhook route tests.

    Checkout session creation returns a canned fake session, refunds are
    recorded instead of sent, and webhook signature verification still uses
    the real implementation with the test signing secret.
    """

    def __init__(self) -> None:
        # The parent's construct_event() only reads the webhook secret; the
        # fake never constructs or uses a real SDK client.
        self._webhook_secret = WEBHOOK_TEST_SECRET
        self._sessions_created = 0
        self.created_params: list[dict[str, Any]] = []
        self.refunded_payment_intents: list[str] = []

    async def create_checkout_session(self, params: Mapping[str, Any]) -> Any:
        self._sessions_created += 1
        self.created_params.append(dict(params))
        return SimpleNamespace(
            id=f"cs_test_{self._sessions_created:04d}",
            url=FAKE_CHECKOUT_SESSION_URL,
        )

    async def refund_payment_intent(self, payment_intent_id: str) -> None:
        self.refunded_payment_intents.append(payment_intent_id)


@pytest.fixture
async def stripe_service(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> FakeStripeService:
    """Replace the Stripe service dependency with the test double."""
    service = FakeStripeService()
    monkeypatch.setitem(app.dependency_overrides, get_stripe_service, lambda: service)
    return service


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
