"""Tests for payment routes."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from httpx2 import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from quickticket.models import (
    Money,
    PurchaseOrder,
    PurchaseOrderStatus,
    Ticket,
    User,
)
from quickticket.payments import CHECKOUT_SESSION_EXPIRY
from tests.fixtures.auth import AuthController
from tests.fixtures.payments import (
    FAKE_CHECKOUT_SESSION_ID,
    FAKE_CHECKOUT_SESSION_URL,
    StubStripeGateway,
    create_paid_event,
)

PURCHASE_ORDER_KEYS = frozenset(
    {
        "id",
        "event_id",
        "quantity",
        "amount_total",
        "status",
        "created_at",
        "completed_at",
    },
)
"""The keys served by :class:`quickticket.routers.payments.PurchaseOrderRead`."""

NONEXISTENT_UUID = UUID("00000000-0000-0000-0000-000000000000")


async def _post_checkout(
    client: AsyncClient,
    event_id: UUID,
    quantity: int,
) -> Response:
    return await client.post(
        f"/api/events/{event_id}/checkout",
        json={"quantity": quantity},
    )


async def test_create_checkout(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    assert auth.user is not None
    event = await create_paid_event(make_session)

    response = await _post_checkout(client, event.id, quantity=2)
    assert response.status_code == 201
    data = response.json()
    assert set(data) == {"order_id", "url"}
    assert data["url"] == FAKE_CHECKOUT_SESSION_URL

    order_id = UUID(data["order_id"])
    async with make_session.begin() as session:
        order = await session.get(PurchaseOrder, order_id)
        assert order is not None
        assert order.event_id == event.id
        assert order.user_id == auth.user.id
        assert order.quantity == 2
        assert order.amount_total == Money(amount=5000, currency="CAD")
        assert order.status == PurchaseOrderStatus.PENDING
        assert order.stripe_session_id == FAKE_CHECKOUT_SESSION_ID
        assert order.completed_at is None

    # The session creation should follow Stripe best practices
    assert len(stripe_stub.created_params) == 1
    params = stripe_stub.created_params[0]
    assert params["mode"] == "payment"
    # Dynamic payment methods: never pin payment_method_types
    assert "payment_method_types" not in params
    assert params["line_items"] == [
        {
            "quantity": 2,
            "price_data": {
                "currency": "cad",
                "unit_amount": 2500,
                "product_data": {
                    "name": event.display_name,
                    "description": event.description,
                },
            },
        },
    ]
    assert params["client_reference_id"] == data["order_id"]
    assert params["customer_email"] == auth.user.email
    assert params["metadata"] == {
        "purchase_order_id": data["order_id"],
        "event_id": str(event.id),
        "user_id": str(auth.user.id),
    }
    expires_at = params["expires_at"]
    assert isinstance(expires_at, int)
    assert expires_at > datetime.now(UTC).timestamp()
    assert params["success_url"] == (
        f"https://test/checkout/success?order_id={data['order_id']}&event_id={event.id}"
    )
    assert params["cancel_url"] == f"https://test/events/{event.id}?checkout=canceled"


async def test_create_checkout_rejects_session_without_url(
    client: AsyncClient,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    event = await create_paid_event(make_session)
    stripe_stub.checkout_url = None

    response = await _post_checkout(client, event.id, quantity=1)

    assert response.status_code == 502
    assert response.json() == {"detail": "Stripe did not return a checkout URL"}
    assert stripe_stub.sessions_created == 1


async def test_create_checkout_reserves_capacity(
    client: AsyncClient,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    event = await create_paid_event(make_session, max_attendees=2)

    response = await _post_checkout(client, event.id, quantity=2)
    assert response.status_code == 201

    # The pending order reserves the event's full capacity
    response = await _post_checkout(client, event.id, quantity=1)
    assert response.status_code == 409


async def test_create_checkout_ignores_stale_pending_orders(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """A lost expiry webhook cannot permanently shrink availability.

    Pending orders older than the checkout session expiry stop reserving
    capacity even if their ``checkout.session.expired`` webhook never
    arrived, so the event's seats become purchasable again.
    """
    assert auth.user is not None
    event = await create_paid_event(make_session, max_attendees=2)

    stale = PurchaseOrder(
        event_id=event.id,
        user_id=auth.user.id,
        quantity=2,
        amount_total=Money(amount=5000, currency="CAD"),
        stripe_session_id="cs_test_stale",
        created_at=datetime.now(UTC) - timedelta(seconds=CHECKOUT_SESSION_EXPIRY + 60),
    )
    async with make_session.begin() as session:
        session.add(stale)

    response = await _post_checkout(client, event.id, quantity=2)
    assert response.status_code == 201


async def test_create_checkout_for_free_event(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """Free events also go through Stripe as no-cost orders.

    Routing RSVPs through Checkout keeps purchases, free or paid, in one
    fulfillment path and lets Stripe analytics see every order.
    """
    assert auth.user is not None
    event = await create_paid_event(make_session, amount=0)

    response = await _post_checkout(client, event.id, quantity=3)
    assert response.status_code == 201
    data = response.json()
    assert set(data) == {"order_id", "url"}

    async with make_session.begin() as session:
        order = await session.get(PurchaseOrder, UUID(data["order_id"]))
        assert order is not None
        assert order.amount_total == Money(amount=0, currency="CAD")

    # Stripe no-cost orders: unit_amount 0, no payment method collected
    params = stripe_stub.created_params[0]
    assert params["line_items"][0]["price_data"]["unit_amount"] == 0
    assert params["customer_email"] == auth.user.email


async def test_create_checkout_rejects_ended_event(
    client: AsyncClient,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime.now(UTC)
    event = await create_paid_event(
        make_session,
        starts_at=now - timedelta(days=2),
        ends_at=now - timedelta(days=1),
    )

    response = await _post_checkout(client, event.id, quantity=1)
    assert response.status_code == 409
    assert "ended" in response.json()["detail"].lower()


async def test_create_checkout_rejects_missing_event(
    client: AsyncClient,
    stripe_stub: StubStripeGateway,
) -> None:
    """A checkout for a nonexistent event is a 404: the path addresses it."""
    response = await _post_checkout(client, NONEXISTENT_UUID, quantity=1)
    assert response.status_code == 404


async def test_create_checkout_rejects_invalid_quantity(
    client: AsyncClient,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    event = await create_paid_event(make_session)

    response = await _post_checkout(client, event.id, quantity=0)
    assert response.status_code == 422

    response = await _post_checkout(client, event.id, quantity=100)
    assert response.status_code == 422


async def test_get_purchase_order(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    assert auth.user is not None
    event = await create_paid_event(make_session)

    response = await _post_checkout(client, event.id, quantity=1)
    order_id = UUID(response.json()["order_id"])

    response = await client.get(f"/api/events/{event.id}/purchase-orders/{order_id}")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    data = response.json()
    assert set(data) == PURCHASE_ORDER_KEYS
    assert data["id"] == str(order_id)
    assert data["event_id"] == str(event.id)
    assert data["quantity"] == 1
    assert data["amount_total"] == Money(amount=2500, currency="CAD").model_dump()
    assert data["status"] == "pending"
    assert data["completed_at"] is None


async def test_get_purchase_order_not_found(
    client: AsyncClient,
    stripe_stub: StubStripeGateway,
) -> None:
    response = await client.get(
        f"/api/events/{NONEXISTENT_UUID}/purchase-orders/{NONEXISTENT_UUID}",
    )
    assert response.status_code == 404
    assert response.json() == {"detail": f"PurchaseOrder not found: {NONEXISTENT_UUID}"}


async def test_get_purchase_order_wrong_event(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """An order queried under a different event 404s like a missing one."""
    assert auth.user is not None
    event = await create_paid_event(make_session)
    other_event = await create_paid_event(make_session)

    response = await _post_checkout(client, event.id, quantity=1)
    order_id = UUID(response.json()["order_id"])

    response = await client.get(f"/api/events/{other_event.id}/purchase-orders/{order_id}")
    assert response.status_code == 404


async def test_get_purchase_order_requires_ownership(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    assert auth.user is not None
    buyer = auth.user
    event = await create_paid_event(make_session)

    response = await _post_checkout(client, event.id, quantity=1)
    order_id = UUID(response.json()["order_id"])

    async with make_session.begin() as session:
        other = User(
            display_name="Other User",
            first_name="Other",
            last_name="User",
            email="other.user@example.com",
        )
        session.add(other)

    auth.user = other
    response = await client.get(f"/api/events/{event.id}/purchase-orders/{order_id}")
    assert response.status_code == 404

    auth.user = buyer
    response = await client.get(f"/api/events/{event.id}/purchase-orders/{order_id}")
    assert response.status_code == 200


async def test_pending_orders_dont_count_issued_tickets(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """A pending order's tickets are only counted once it completes."""
    assert auth.user is not None
    event = await create_paid_event(make_session, max_attendees=5)

    response = await _post_checkout(client, event.id, quantity=5)
    assert response.status_code == 201
    order_id = UUID(response.json()["order_id"])

    # Mark the order as completed as the webhook would, with its tickets
    async with make_session.begin() as session:
        order = await session.get(PurchaseOrder, order_id)
        assert order is not None
        order.status = PurchaseOrderStatus.COMPLETED
        order.completed_at = datetime.now(UTC)
        session.add_all(
            Ticket(
                event_id=event.id,
                user_id=auth.user.id,
                paid_cost=Money(amount=2500, currency="CAD"),
                order_id=order.id,
            )
            for _ in range(order.quantity)
        )

    # Issued tickets are still counted; a new checkout cannot oversell
    response = await _post_checkout(client, event.id, quantity=1)
    assert response.status_code == 409

    # ...but a failed order releases its reservation
    async with make_session.begin() as session:
        order = await session.get(PurchaseOrder, order_id)
        assert order is not None
        order.status = PurchaseOrderStatus.FAILED
        tickets = (
            (await session.execute(select(Ticket).where(Ticket.event_id == event.id)))
            .scalars()
            .all()
        )
        for ticket in tickets:
            await session.delete(ticket)

    response = await _post_checkout(client, event.id, quantity=1)
    assert response.status_code == 201
