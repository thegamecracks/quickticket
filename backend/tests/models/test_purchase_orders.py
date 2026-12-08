"""Tests for purchase order ORM models and their delete cascades."""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from quickticket.models import Money, PurchaseOrder, PurchaseOrderStatus, Ticket
from tests.fixtures.dataset import DatasetLoader


async def test_delete_purchase_order_keeps_tickets(
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """Deleting a purchase order leaves its tickets without an order.

    ``Ticket.order_id`` is nullable with ON DELETE SET NULL, so the order's
    tickets must survive the delete rather than be removed with it.
    """
    await dataset_loader.load()
    dataset = dataset_loader.dataset

    async with make_session.begin() as session:
        order = PurchaseOrder(
            event_id=dataset.events[0].id,
            user_id=dataset.users[0].id,
            quantity=1,
            amount_total=Money(amount=10, currency="CAD"),
            status=PurchaseOrderStatus.COMPLETED,
        )
        ticket = Ticket(
            event_id=dataset.events[0].id,
            user_id=dataset.users[0].id,
            paid_cost=Money(amount=10, currency="CAD"),
            purchase_order=order,
        )
        session.add_all([order, ticket])

    async with make_session.begin() as session:
        target = await session.get(PurchaseOrder, order.id)
        assert target is not None
        await session.delete(target)

    async with make_session() as session:
        saved = await session.get(Ticket, ticket.id)
        assert saved is not None
        assert saved.order_id is None
