"""Tests for the address location migration."""

import json
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from quickticket.models import Point

BACKEND_DIR = Path(__file__).parents[2]
"""The backend directory containing the Alembic scripts."""


def _upgrade(db_path: Path, revision: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BACKEND__DB__URL", f"sqlite+aiosqlite:///{db_path}")
    config = Config()
    config.set_main_option("script_location", str(BACKEND_DIR / "src/quickticket/alembic"))
    command.upgrade(config, revision)


def test_upgrade_populated_address_table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "quickticket.db"
    _upgrade(db_path, "2376a3c64583", monkeypatch)

    address_id = "0123456789abcdef0123456789abcdef"
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "INSERT INTO address"
            " (address_id, user_id, line_1, line_2, city, province, postal_code)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                address_id,
                "fedcba9876543210fedcba9876543210",
                "Home",
                "Apt 2",
                "Halifax",
                "NS",
                "B3H 1A1",
            ),
        )

    _upgrade(db_path, "baca18ee95bf", monkeypatch)

    with sqlite3.connect(db_path) as connection:
        row = connection.execute(
            "SELECT display_name, location_coords FROM address WHERE address_id = ?",
            (address_id,),
        ).fetchone()
        not_null = connection.execute(
            "SELECT \"notnull\" FROM pragma_table_info('address') WHERE name = 'location_coords'",
        ).fetchone()

    assert row is not None
    display_name, location_coords = row
    assert display_name == "Home, Apt 2, Halifax, NS, B3H 1A1"
    assert Point.model_validate(json.loads(location_coords)) == Point(
        lat=43.78560388276393,
        lng=-79.2281157254843,
    )
    assert not_null == (1,)
