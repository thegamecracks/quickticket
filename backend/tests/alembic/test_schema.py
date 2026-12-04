"""Tests that migrations and models describe the same schema."""

import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config


def test_migrations_match_models(alembic_config: Config) -> None:
    """A fresh migration must leave no autogenerate diff against the models."""
    command.upgrade(alembic_config, "head")
    command.check(alembic_config)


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

    with sqlite3.connect(migration_db_path) as connection:
        row = connection.execute(
            "SELECT \"unique\", partial FROM pragma_index_list('organization_member')"
            " WHERE name = ?",
            ("uq_organization_member_user_id_owner",),
        ).fetchone()

    assert row == (1, 1)
