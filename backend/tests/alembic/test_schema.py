"""Tests that migrations and models describe the same schema."""

from alembic import command
from alembic.config import Config


def test_migrations_match_models(alembic_config: Config) -> None:
    """A fresh migration must leave no autogenerate diff against the models."""
    command.upgrade(alembic_config, "head")
    command.check(alembic_config)
