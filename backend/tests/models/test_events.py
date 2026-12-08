"""Tests for event ORM models and their delete cascades."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from quickticket.models import Event, Ticket
from tests.fixtures.dataset import DatasetLoader


async def test_delete_event_deletes_tickets(
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """Deleting an event deletes its tickets.

    ``Event.tickets`` sets ``passive_deletes=True``, so the ORM leaves the
    children to the FK's ON DELETE CASCADE instead of loading them to null out
    a non-nullable column.
    """
    await dataset_loader.load()
    dataset = dataset_loader.dataset
    event = next(
        item for item in dataset.events if any(t.event_id == item.id for t in dataset.tickets)
    )
    ticket_ids = [ticket.id for ticket in dataset.tickets if ticket.event_id == event.id]

    async with make_session.begin() as session:
        target = await session.get(Event, event.id)
        assert target is not None
        await session.delete(target)

    async with make_session() as session:
        remaining = await session.scalars(select(Ticket.id).where(Ticket.id.in_(ticket_ids)))
        assert list(remaining) == []
