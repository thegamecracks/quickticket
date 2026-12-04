"""Store saved locations instead of postal addresses.

Revision ID: baca18ee95bf
Revises: 2376a3c64583
Create Date: 2026-12-04 00:48:49.048168+00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "baca18ee95bf"
down_revision: str | Sequence[str] | None = "2376a3c64583"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("address", schema=None) as batch_op:
        batch_op.alter_column("line_1", new_column_name="display_name")
        batch_op.add_column(
            sa.Column(
                "location_coords",
                sa.JSON(none_as_null=True),
                nullable=False,
            ),
        )
        batch_op.add_column(
            sa.Column(
                "created_at",
                sa.DateTime(),
                server_default=sa.text("(CURRENT_TIMESTAMP)"),
                nullable=False,
            ),
        )
        batch_op.create_index(batch_op.f("ix_address_created_at"), ["created_at"], unique=False)
        batch_op.drop_column("line_2")
        batch_op.drop_column("city")
        batch_op.drop_column("province")
        batch_op.drop_column("postal_code")


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("address", schema=None) as batch_op:
        batch_op.alter_column("display_name", new_column_name="line_1")
        batch_op.add_column(
            sa.Column(
                "line_2",
                sa.String(length=128),
                server_default=sa.text("('')"),
                nullable=False,
            ),
        )
        batch_op.add_column(
            sa.Column(
                "city",
                sa.String(length=128),
                server_default=sa.text("('')"),
                nullable=False,
            ),
        )
        batch_op.add_column(
            sa.Column(
                "province",
                sa.String(length=128),
                server_default=sa.text("('')"),
                nullable=False,
            ),
        )
        batch_op.add_column(
            sa.Column(
                "postal_code",
                sa.String(length=128),
                server_default=sa.text("('')"),
                nullable=False,
            ),
        )
        batch_op.drop_index(batch_op.f("ix_address_created_at"))
        batch_op.drop_column("location_coords")
        batch_op.drop_column("created_at")
