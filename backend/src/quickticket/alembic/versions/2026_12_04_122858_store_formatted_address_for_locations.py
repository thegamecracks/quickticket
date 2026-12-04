"""Store the formatted address of a location.

Revision ID: 88dd06714d28
Revises: 73639b2d634f
Create Date: 2026-12-04 12:28:58.332905+00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "88dd06714d28"
down_revision: str | Sequence[str] | None = "73639b2d634f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Locations saved before this migration only kept their coordinates, so the
    # column is nullable rather than given a placeholder address.
    with op.batch_alter_table("location", schema=None) as batch_op:
        batch_op.add_column(sa.Column("formatted_address", sa.String(length=256), nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("location", schema=None) as batch_op:
        batch_op.drop_column("formatted_address")
