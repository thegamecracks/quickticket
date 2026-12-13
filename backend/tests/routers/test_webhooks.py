"""Tests for Stripe webhook routes."""

import json
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID

from asynctasq import FunctionTask
from httpx2 import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql.functions import count

from quickticket.models import (
    Event,
    Money,
    PurchaseOrder,
    PurchaseOrderStatus,
    Ticket,
)
from tests.fixtures.auth import AuthController
from tests.fixtures.payments import (
    StubStripeGateway,
    create_paid_event,
    sign_webhook_payload,
    stripe_checkout_event,
)


async def _create_pending_order(
    make_session: async_sessionmaker[AsyncSession],
    auth: AuthController,
    event: Event,
    *,
    quantity: int = 2,
    amount_total: int = 5000,
    stripe_session_id: str,
) -> PurchaseOrder:
    assert auth.user is not None
    async with make_session.begin() as session:
        order = PurchaseOrder(
            event_id=event.id,
            user_id=auth.user.id,
            quantity=quantity,
            amount_total=Money(amount=amount_total, currency="CAD"),
            stripe_session_id=stripe_session_id,
        )
        session.add(order)
    return order


async def _post_webhook(
    client: AsyncClient,
    event: dict[str, Any],
    *,
    signature: str | None = None,
    omit_signature: bool = False,
) -> Response:
    payload = json.dumps(event).encode()
    headers = {}
    if not omit_signature:
        headers["stripe-signature"] = (
            signature if signature is not None else sign_webhook_payload(payload)
        )
    return await client.post("/api/webhooks/stripe", content=payload, headers=headers)


async def _count_tickets(make_session: async_sessionmaker[AsyncSession], event_id: UUID) -> int:
    async with make_session.begin() as session:
        query = select(count()).select_from(Ticket).where(Ticket.event_id == event_id)
        result = await session.execute(query)
        return result.scalar_one()


def dispatched_ticket_ids(dispatcher: AsyncMock) -> list[UUID]:
    """Return the ticket IDs of every receipt the route queued for dispatch."""
    ticket_ids = []
    for call in dispatcher.dispatch.call_args_list:
        queued = call.args[0]
        assert isinstance(queued, FunctionTask)
        (ticket_id,) = queued.args
        assert isinstance(ticket_id, UUID)
        ticket_ids.append(ticket_id)
    return ticket_ids


async def _ticket_ids(
    make_session: async_sessionmaker[AsyncSession],
    order: PurchaseOrder,
) -> set[UUID]:
    async with make_session.begin() as session:
        query = select(Ticket.id).where(Ticket.order_id == order.id)
        return set((await session.execute(query)).scalars())


async def test_webhook_completes_paid_order(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    assert auth.user is not None
    event = await create_paid_event(make_session)
    order = await _create_pending_order(make_session, auth, event, stripe_session_id="cs_test_1")

    response = await _post_webhook(
        client,
        stripe_checkout_event(
            "checkout.session.completed",
            "cs_test_1",
            amount_total=5000,
            payment_intent="pi_test_1",
        ),
    )
    assert response.status_code == 200
    assert response.json() == {"received": True}

    async with make_session.begin() as session:
        completed = await session.get(PurchaseOrder, order.id)
        assert completed is not None
        assert completed.status == PurchaseOrderStatus.COMPLETED
        assert completed.completed_at is not None
        assert completed.payment_intent_id == "pi_test_1"

        tickets = (
            (await session.execute(select(Ticket).where(Ticket.order_id == order.id)))
            .scalars()
            .all()
        )
        assert len(tickets) == 2
        assert {ticket.event_id for ticket in tickets} == {event.id}
        assert {ticket.user_id for ticket in tickets} == {auth.user.id}
        assert all(ticket.paid_cost == Money(amount=2500, currency="CAD") for ticket in tickets)


async def test_webhook_ticket_costs_add_up_to_the_amount_charged(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """A total that does not divide evenly is split without losing cents.

    Discounts or taxes can make an order total non-divisible by its quantity.
    The leftover cents are spread across the first tickets so the tickets add
    up to exactly what the buyer was charged.
    """
    event = await create_paid_event(make_session)
    order = await _create_pending_order(
        make_session,
        auth,
        event,
        quantity=3,
        amount_total=2501,
        stripe_session_id="cs_test_1",
    )

    response = await _post_webhook(
        client,
        stripe_checkout_event(
            "checkout.session.completed",
            "cs_test_1",
            amount_total=2501,
            payment_intent="pi_test_1",
        ),
    )
    assert response.status_code == 200

    async with make_session.begin() as session:
        tickets = (
            (await session.execute(select(Ticket).where(Ticket.order_id == order.id)))
            .scalars()
            .all()
        )
        assert sorted(ticket.paid_cost.amount for ticket in tickets) == [833, 834, 834]
        assert sum(ticket.paid_cost.amount for ticket in tickets) == 2501


async def test_webhook_is_idempotent(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    event = await create_paid_event(make_session)
    await _create_pending_order(make_session, auth, event, stripe_session_id="cs_test_1")

    event_payload = stripe_checkout_event(
        "checkout.session.completed",
        "cs_test_1",
        amount_total=5000,
    )
    for _ in range(2):
        response = await _post_webhook(client, event_payload)
        assert response.status_code == 200

    assert await _count_tickets(make_session, event.id) == 2


async def test_webhook_dispatches_a_receipt_per_ticket(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
    asynctasq_dispatcher: AsyncMock,
) -> None:
    event = await create_paid_event(make_session)
    order = await _create_pending_order(make_session, auth, event, stripe_session_id="cs_test_1")

    response = await _post_webhook(
        client,
        stripe_checkout_event(
            "checkout.session.completed",
            "cs_test_1",
            amount_total=5000,
            payment_intent="pi_test_1",
        ),
    )
    assert response.status_code == 200

    receipts = dispatched_ticket_ids(asynctasq_dispatcher)
    assert len(receipts) == 2
    assert set(receipts) == await _ticket_ids(make_session, order)


async def test_webhook_dispatches_no_receipt_for_a_replayed_session(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
    asynctasq_dispatcher: AsyncMock,
) -> None:
    """Stripe resends events; a replay must not mail the buyer twice."""
    event = await create_paid_event(make_session)
    order = await _create_pending_order(make_session, auth, event, stripe_session_id="cs_test_1")

    event_payload = stripe_checkout_event(
        "checkout.session.completed",
        "cs_test_1",
        amount_total=5000,
        payment_intent="pi_test_1",
    )
    for _ in range(2):
        response = await _post_webhook(client, event_payload)
        assert response.status_code == 200

    assert set(dispatched_ticket_ids(asynctasq_dispatcher)) == await _ticket_ids(
        make_session,
        order,
    )


async def test_webhook_skips_unpaid_completed_session(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """Delayed-notification sessions complete before their payment settles."""
    event = await create_paid_event(make_session)
    order = await _create_pending_order(make_session, auth, event, stripe_session_id="cs_test_1")

    response = await _post_webhook(
        client,
        stripe_checkout_event(
            "checkout.session.completed",
            "cs_test_1",
            payment_status="unpaid",
            amount_total=5000,
        ),
    )
    assert response.status_code == 200

    async with make_session.begin() as session:
        unchanged = await session.get(PurchaseOrder, order.id)
        assert unchanged is not None
        assert unchanged.status == PurchaseOrderStatus.PENDING
    assert await _count_tickets(make_session, event.id) == 0


async def test_webhook_completes_free_order(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """Free sessions carry no PaymentIntent and use no_payment_required."""
    event = await create_paid_event(make_session, amount=0)
    order = await _create_pending_order(
        make_session,
        auth,
        event,
        amount_total=0,
        stripe_session_id="cs_test_1",
    )

    response = await _post_webhook(
        client,
        stripe_checkout_event(
            "checkout.session.completed",
            "cs_test_1",
            payment_status="no_payment_required",
            amount_total=0,
            payment_intent=None,
        ),
    )
    assert response.status_code == 200

    async with make_session.begin() as session:
        completed = await session.get(PurchaseOrder, order.id)
        assert completed is not None
        assert completed.status == PurchaseOrderStatus.COMPLETED
        assert completed.completed_at is not None
        assert completed.payment_intent_id is None

        tickets = (
            (await session.execute(select(Ticket).where(Ticket.order_id == order.id)))
            .scalars()
            .all()
        )
        assert len(tickets) == 2
        assert all(ticket.paid_cost == Money(amount=0, currency="CAD") for ticket in tickets)


async def test_webhook_completes_async_payment_succeeded(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    event = await create_paid_event(make_session)
    order = await _create_pending_order(make_session, auth, event, stripe_session_id="cs_test_1")

    response = await _post_webhook(
        client,
        stripe_checkout_event(
            "checkout.session.async_payment_succeeded",
            "cs_test_1",
            amount_total=5000,
        ),
    )
    assert response.status_code == 200

    async with make_session.begin() as session:
        completed = await session.get(PurchaseOrder, order.id)
        assert completed is not None
        assert completed.status == PurchaseOrderStatus.COMPLETED
    assert await _count_tickets(make_session, event.id) == 2


async def test_webhook_fails_async_payment(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    event = await create_paid_event(make_session)
    order = await _create_pending_order(make_session, auth, event, stripe_session_id="cs_test_1")

    response = await _post_webhook(
        client,
        stripe_checkout_event("checkout.session.async_payment_failed", "cs_test_1"),
    )
    assert response.status_code == 200

    async with make_session.begin() as session:
        failed = await session.get(PurchaseOrder, order.id)
        assert failed is not None
        assert failed.status == PurchaseOrderStatus.FAILED
    assert await _count_tickets(make_session, event.id) == 0


async def test_webhook_expires_session(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    event = await create_paid_event(make_session)
    order = await _create_pending_order(make_session, auth, event, stripe_session_id="cs_test_1")

    response = await _post_webhook(
        client,
        stripe_checkout_event("checkout.session.expired", "cs_test_1"),
    )
    assert response.status_code == 200

    async with make_session.begin() as session:
        expired = await session.get(PurchaseOrder, order.id)
        assert expired is not None
        assert expired.status == PurchaseOrderStatus.EXPIRED
    assert await _count_tickets(make_session, event.id) == 0


async def test_webhook_fails_oversold_free_order_without_refund(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """A free order that no longer fits has no PaymentIntent to refund."""
    event = await create_paid_event(make_session, amount=0, max_attendees=1)
    first = await _create_pending_order(
        make_session,
        auth,
        event,
        quantity=1,
        amount_total=0,
        stripe_session_id="cs_test_1",
    )
    second = await _create_pending_order(
        make_session,
        auth,
        event,
        quantity=1,
        amount_total=0,
        stripe_session_id="cs_test_2",
    )

    for session_id in ("cs_test_1", "cs_test_2"):
        response = await _post_webhook(
            client,
            stripe_checkout_event(
                "checkout.session.completed",
                session_id,
                amount_total=0,
                payment_intent=None,
            ),
        )
        assert response.status_code == 200

    async with make_session.begin() as session:
        first_completed = await session.get(PurchaseOrder, first.id)
        assert first_completed is not None
        assert first_completed.status == PurchaseOrderStatus.COMPLETED
        failed = await session.get(PurchaseOrder, second.id)
        assert failed is not None
        assert failed.status == PurchaseOrderStatus.FAILED

    assert await _count_tickets(make_session, event.id) == 1
    assert stripe_stub.refunded_payment_intents == []


async def test_webhook_rejects_invalid_signature(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    event = await create_paid_event(make_session)
    order = await _create_pending_order(make_session, auth, event, stripe_session_id="cs_test_1")

    response = await _post_webhook(
        client,
        stripe_checkout_event("checkout.session.completed", "cs_test_1"),
        signature=sign_webhook_payload(b"tampered payload", "whsec_wrong_secret"),
    )
    assert response.status_code == 400

    async with make_session.begin() as session:
        unchanged = await session.get(PurchaseOrder, order.id)
        assert unchanged is not None
        assert unchanged.status == PurchaseOrderStatus.PENDING


async def test_webhook_rejects_missing_signature(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    event = await create_paid_event(make_session)
    order = await _create_pending_order(make_session, auth, event, stripe_session_id="cs_test_1")

    response = await _post_webhook(
        client,
        stripe_checkout_event("checkout.session.completed", "cs_test_1"),
        omit_signature=True,
    )
    assert response.status_code == 400

    async with make_session.begin() as session:
        unchanged = await session.get(PurchaseOrder, order.id)
        assert unchanged is not None
        assert unchanged.status == PurchaseOrderStatus.PENDING


async def test_webhook_ignores_unknown_session(
    client: AsyncClient,
    stripe_stub: StubStripeGateway,
) -> None:
    response = await _post_webhook(
        client,
        stripe_checkout_event("checkout.session.completed", "cs_test_unknown"),
    )
    assert response.status_code == 200
    assert response.json() == {"received": True}


async def test_webhook_ignores_unknown_expired_session(
    client: AsyncClient,
    stripe_stub: StubStripeGateway,
) -> None:
    response = await _post_webhook(
        client,
        stripe_checkout_event("checkout.session.expired", "cs_test_unknown"),
    )

    assert response.status_code == 200
    assert response.json() == {"received": True}


async def test_webhook_ignores_unhandled_event_type(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    event = await create_paid_event(make_session)
    order = await _create_pending_order(make_session, auth, event, stripe_session_id="cs_test_1")

    response = await _post_webhook(
        client,
        stripe_checkout_event("checkout.session.unknown", "cs_test_1"),
    )
    assert response.status_code == 200

    async with make_session.begin() as session:
        unchanged = await session.get(PurchaseOrder, order.id)
        assert unchanged is not None
        assert unchanged.status == PurchaseOrderStatus.PENDING


async def test_webhook_fails_and_refunds_oversold_order(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
    asynctasq_dispatcher: AsyncMock,
) -> None:
    """A paid order that no longer fits the event is refunded, not fulfilled."""
    event = await create_paid_event(make_session, amount=2500, max_attendees=1)
    first = await _create_pending_order(
        make_session,
        auth,
        event,
        quantity=1,
        amount_total=2500,
        stripe_session_id="cs_test_1",
    )
    second = await _create_pending_order(
        make_session,
        auth,
        event,
        quantity=1,
        amount_total=2500,
        stripe_session_id="cs_test_2",
    )

    response = await _post_webhook(
        client,
        stripe_checkout_event(
            "checkout.session.completed",
            "cs_test_1",
            amount_total=2500,
            payment_intent="pi_1",
        ),
    )
    assert response.status_code == 200
    assert await _count_tickets(make_session, event.id) == 1

    response = await _post_webhook(
        client,
        stripe_checkout_event(
            "checkout.session.completed",
            "cs_test_2",
            amount_total=2500,
            payment_intent="pi_2",
        ),
    )
    assert response.status_code == 200

    async with make_session.begin() as session:
        first_completed = await session.get(PurchaseOrder, first.id)
        assert first_completed is not None
        assert first_completed.status == PurchaseOrderStatus.COMPLETED
        failed = await session.get(PurchaseOrder, second.id)
        assert failed is not None
        assert failed.status == PurchaseOrderStatus.FAILED
    assert await _count_tickets(make_session, event.id) == 1
    assert stripe_stub.refunded_payment_intents == ["pi_2"]
    assert stripe_stub.refund_idempotency_keys == [f"refund-{second.id}"]
    # Only the order that issued a ticket gets a receipt.
    assert set(dispatched_ticket_ids(asynctasq_dispatcher)) == await _ticket_ids(
        make_session,
        first,
    )


async def test_webhook_fails_and_refunds_amount_mismatch(
    client: AsyncClient,
    auth: AuthController,
    stripe_stub: StubStripeGateway,
    make_session: async_sessionmaker[AsyncSession],
    asynctasq_dispatcher: AsyncMock,
) -> None:
    event = await create_paid_event(make_session)
    order = await _create_pending_order(make_session, auth, event, stripe_session_id="cs_test_1")

    response = await _post_webhook(
        client,
        stripe_checkout_event(
            "checkout.session.completed",
            "cs_test_1",
            amount_total=9999,
            payment_intent="pi_test_1",
        ),
    )
    assert response.status_code == 200

    async with make_session.begin() as session:
        failed = await session.get(PurchaseOrder, order.id)
        assert failed is not None
        assert failed.status == PurchaseOrderStatus.FAILED
    assert await _count_tickets(make_session, event.id) == 0
    assert stripe_stub.refunded_payment_intents == ["pi_test_1"]
    assert stripe_stub.refund_idempotency_keys == [f"refund-{order.id}"]
    assert dispatched_ticket_ids(asynctasq_dispatcher) == []
