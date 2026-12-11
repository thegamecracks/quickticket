"""Tests for the Stripe service and its dependency provider."""

import json
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi import HTTPException
from fastapi.datastructures import State
from stripe import SignatureVerificationError, StripeClient
from stripe.checkout import Session

from quickticket.dependencies.stripe import (
    CheckoutSessionLineItem,
    CheckoutSessionParams,
    CheckoutSessionPriceData,
    CheckoutSessionProductData,
    StripeService,
    get_stripe_service,
)
from quickticket.settings import Settings, StripeSettings
from tests.fixtures.payments import WEBHOOK_TEST_SECRET, sign_webhook_payload

API_KEY = "sk_test_fake"
SESSION_ID = "cs_test_fake"


class FakeStripeClient:
    """Record the calls the service makes instead of reaching Stripe."""

    def __init__(self) -> None:
        self.checkout_params: list[dict[str, Any]] = []
        self.refund_params: list[dict[str, Any]] = []
        self.refund_options: list[dict[str, Any]] = []
        self.session = Session.construct_from(
            {
                "id": SESSION_ID,
                "object": "checkout.session",
                "url": "https://checkout.stripe.com/c/pay/fake",
            },
            API_KEY,
        )
        self.v1 = SimpleNamespace(
            checkout=SimpleNamespace(
                sessions=SimpleNamespace(create_async=self._create_checkout_session),
            ),
            refunds=SimpleNamespace(create_async=self._refund),
        )

    async def _create_checkout_session(self, params: dict[str, Any]) -> Session:
        self.checkout_params.append(params)
        return self.session

    async def _refund(self, params: dict[str, Any], options: dict[str, Any]) -> None:
        self.refund_params.append(params)
        self.refund_options.append(options)


def make_service(
    *,
    webhook_secret: str | None = WEBHOOK_TEST_SECRET,
) -> tuple[StripeService, FakeStripeClient]:
    client = FakeStripeClient()
    service = StripeService(
        client=cast("StripeClient", client),
        webhook_secret=webhook_secret,
    )
    return service, client


def make_params() -> CheckoutSessionParams:
    return CheckoutSessionParams(
        mode="payment",
        line_items=[
            CheckoutSessionLineItem(
                quantity=2,
                price_data=CheckoutSessionPriceData(
                    currency="cad",
                    unit_amount=2500,
                    product_data=CheckoutSessionProductData(
                        name="Winter Show",
                        description="An evening of music.",
                    ),
                ),
            ),
        ],
        success_url="https://tickets.example/success",
        cancel_url="https://tickets.example/cancel",
        client_reference_id="order-id",
        customer_email="buyer@example.com",
        metadata={"order_id": "order-id", "event_id": "event-id"},
        expires_at=1_700_000_000,
    )


async def test_create_checkout_session_sends_wire_params() -> None:
    service, client = make_service()

    session = await service.create_checkout_session(make_params())

    assert session is client.session
    assert client.checkout_params == [
        {
            "mode": "payment",
            "line_items": [
                {
                    "quantity": 2,
                    "price_data": {
                        "currency": "cad",
                        "unit_amount": 2500,
                        "product_data": {
                            "name": "Winter Show",
                            "description": "An evening of music.",
                        },
                    },
                },
            ],
            "success_url": "https://tickets.example/success",
            "cancel_url": "https://tickets.example/cancel",
            "client_reference_id": "order-id",
            "customer_email": "buyer@example.com",
            "metadata": {"order_id": "order-id", "event_id": "event-id"},
            "expires_at": 1_700_000_000,
        },
    ]


def test_construct_event_verifies_signature() -> None:
    service, _ = make_service()
    payload = json.dumps(
        {
            "id": "evt_fake",
            "object": "event",
            "type": "checkout.session.completed",
            "data": {"object": {"id": SESSION_ID, "object": "checkout.session"}},
        },
    ).encode()

    event = service.construct_event(payload, sign_webhook_payload(payload))

    assert event.id == "evt_fake"
    assert event.type == "checkout.session.completed"


def test_construct_event_rejects_missing_secret() -> None:
    service, _ = make_service(webhook_secret=None)

    with pytest.raises(ValueError, match="webhook secret is not configured"):
        service.construct_event(b"{}", "t=1,v1=deadbeef")


def test_construct_event_rejects_missing_signature() -> None:
    service, _ = make_service()

    with pytest.raises(ValueError, match="Missing stripe-signature header"):
        service.construct_event(b"{}", None)


def test_construct_event_rejects_invalid_signature() -> None:
    service, _ = make_service()

    with pytest.raises(SignatureVerificationError):
        service.construct_event(b"{}", "t=1,v1=deadbeef")


async def test_refund_payment_intent_sends_idempotency_key() -> None:
    service, client = make_service()

    await service.refund_payment_intent("pi_fake", idempotency_key="refund-order-id")

    assert client.refund_params == [{"payment_intent": "pi_fake"}]
    assert client.refund_options == [{"idempotency_key": "refund-order-id"}]


async def test_get_stripe_service_requires_configuration() -> None:
    with pytest.raises(HTTPException) as exc_info:
        await get_stripe_service(state=State(), settings=Settings(_env_file=None))

    assert exc_info.value.status_code == 503


async def test_get_stripe_service_caches_on_state() -> None:
    settings = Settings(
        _env_file=None,
        stripe=StripeSettings(api_key=API_KEY, webhook_secret=WEBHOOK_TEST_SECRET),
    )
    state = State()

    service = await get_stripe_service(state=state, settings=settings)
    again = await get_stripe_service(state=state, settings=settings)

    assert isinstance(service, StripeService)
    assert again is service
    assert state.stripe_service is service
