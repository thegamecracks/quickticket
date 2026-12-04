"""Fixtures for Alembic migration tests."""

from pathlib import Path

import pytest
from alembic.config import Config

BACKEND_DIR = Path(__file__).parents[2]
"""The backend directory containing the Alembic scripts."""


@pytest.fixture
def migration_db_path(tmp_path: Path) -> Path:
    """Return a throwaway SQLite database path for one migration test."""
    return tmp_path / "quickticket.db"


@pytest.fixture
def alembic_config(
    migration_db_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Config:
    """Configure Alembic to migrate the throwaway database."""
    monkeypatch.setenv("BACKEND__DB__URL", f"sqlite+aiosqlite:///{migration_db_path}")
    config = Config()
    config.set_main_option("script_location", str(BACKEND_DIR / "src/quickticket/alembic"))
    return config
