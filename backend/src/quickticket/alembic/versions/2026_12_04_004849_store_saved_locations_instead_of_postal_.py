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
    op.execute(sa.text("DELETE FROM address"))

    with op.batch_alter_table("address", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "display_name",
                sa.String(length=128),
                server_default=sa.text("('')"),
                nullable=False,
            ),
        )
        batch_op.add_column(
            sa.Column(
                "location_coords",
                sa.JSON(none_as_null=True),
                nullable=False,
            ),
        )
        batch_op.drop_column("line_1")
        batch_op.drop_column("postal_code")
        batch_op.drop_column("line_2")
        batch_op.drop_column("province")
        batch_op.drop_column("city")


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("address", schema=None) as batch_op:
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
                "line_2",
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
        batch_op.add_column(
            sa.Column(
                "line_1",
                sa.String(length=128),
                server_default=sa.text("('')"),
                nullable=False,
            ),
        )
        batch_op.drop_column("location_coords")
        batch_op.drop_column("display_name")
