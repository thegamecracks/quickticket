"""Tests for user ORM defaults and timestamp handling."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from quickticket.models import User


async def test_uuid_default() -> None:
    """The id is a time-ordered UUIDv7, which is why it comes from a factory."""
    user = User(
        display_name="Display Name",
        first_name="First",
        last_name="Last",
        email="user@example.com",
    )

    assert isinstance(user.id, UUID)
    assert user.id.version == 7


async def test_current_timestamp_server_default(
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    async with make_session.begin() as session:
        user = User(
            display_name="Display Name",
            first_name="First",
            last_name="Last",
            email="user@example.com",
        )
        assert user.created_at == None  # noqa: E711  # bypass ty's dead code lint with equality

        session.add(user)
        await session.flush()
        await session.refresh(user)

        assert user.created_at is not None


async def test_persisting_timezone_aware_datetime(
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    async with make_session.begin() as session:
        user = User(
            display_name="Display Name",
            first_name="First",
            last_name="Last",
            email="user@example.com",
            created_at=datetime(2026, 10, 1, tzinfo=UTC),
        )
        session.add(user)

    async with make_session.begin() as session:
        saved = await session.get(User, user.id)

    assert saved is not None
    assert saved.created_at.tzinfo is not None
    assert saved.created_at == user.created_at
