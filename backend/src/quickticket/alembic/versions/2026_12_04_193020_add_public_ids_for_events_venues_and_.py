"""Add public IDs for events, venues, and organizations.

Revision ID: 1eb452974422
Revises: 88dd06714d28
Create Date: 2026-12-04 19:30:20.651674+00:00

"""

import secrets
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "1eb452974422"
down_revision: str | Sequence[str] | None = "88dd06714d28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PUBLIC_ID_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_PUBLIC_ID_LENGTH = 6


def _generate_public_id() -> str:
    return "".join(secrets.choice(_PUBLIC_ID_ALPHABET) for _ in range(_PUBLIC_ID_LENGTH))


def _backfill(table: str, primary_key: str) -> None:
    connection = op.get_bind()
    # Table and column names are literals supplied by this module.
    rows = connection.execute(sa.text(f"SELECT {primary_key} FROM {table}")).fetchall()  # noqa: S608
    seen: set[str] = set()
    for (row_id,) in rows:
        public_id = _generate_public_id()
        while public_id in seen:
            public_id = _generate_public_id()
        seen.add(public_id)
        connection.execute(
            sa.text(
                f"UPDATE {table} SET public_id = :public_id WHERE {primary_key} = :row_id",  # noqa: S608
            ),
            {"public_id": public_id, "row_id": row_id},
        )


def upgrade() -> None:
    """Upgrade schema."""
    for table, primary_key in (
        ("event", "event_id"),
        ("organization", "organization_id"),
        ("venue", "venue_id"),
    ):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column("public_id", sa.String(length=6), nullable=True))

        _backfill(table, primary_key)

        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.alter_column(
                "public_id",
                existing_type=sa.String(length=6),
                nullable=False,
            )
            batch_op.create_index(
                batch_op.f(f"ix_{table}_public_id"),
                ["public_id"],
                unique=True,
            )


def downgrade() -> None:
    """Downgrade schema."""
    for table in ("venue", "organization", "event"):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_index(batch_op.f(f"ix_{table}_public_id"))
            batch_op.drop_column("public_id")
