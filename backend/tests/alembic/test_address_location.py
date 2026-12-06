"""Tests for the address location migration."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.config import Config

from quickticket.models import Point


def test_upgrade_populated_address_table(
    alembic_config: Config,
    migration_db_path: Path,
) -> None:
    command.upgrade(alembic_config, "2376a3c64583")

    address_id = "0123456789abcdef0123456789abcdef"
    with closing(sqlite3.connect(migration_db_path)) as conn, conn:
        conn.execute(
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

    command.upgrade(alembic_config, "baca18ee95bf")

    with closing(sqlite3.connect(migration_db_path)) as conn:
        row = conn.execute(
            "SELECT display_name, location_coords FROM address WHERE address_id = ?",
            (address_id,),
        ).fetchone()
        not_null = conn.execute(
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
