"""Tests that migrations and models describe the same schema."""

import sqlite3
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def test_migrations_match_models(alembic_config: Config) -> None:
    """A fresh migration must leave no autogenerate diff against the models."""
    command.upgrade(alembic_config, "head")
    command.check(alembic_config)


def test_migrations_run_after_an_async_fixture(
    alembic_config: Config,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    """Migration commands must work in a session that used an async fixture.

    Requesting ``make_session`` creates the session-scoped engine, which keeps
    AnyIO's pytest runner leased for the rest of the session. While leased, its
    "current async library" marker is set even though no loop is running, which
    made the migration environment refuse to start. Ordering the alembic tests
    before every async test hid the problem.
    """
    command.upgrade(alembic_config, "head")


def test_owner_unique_index_survives_migrations(
    alembic_config: Config,
    migration_db_path: Path,
) -> None:
    """A table rebuild must not silently drop the owner index.

    SQLite's batch mode recreates a table from reflected DDL, and autogenerate
    does not diff indexes' partial predicates, so a later migration could lose
    the index without any other test noticing.
    """
    command.upgrade(alembic_config, "head")

    with closing(sqlite3.connect(migration_db_path)) as conn:
        row = conn.execute(
            "SELECT \"unique\", partial FROM pragma_index_list('organization_member')"
            " WHERE name = ?",
            ("uq_organization_member_user_id_owner",),
        ).fetchone()

    assert row == (1, 1)
