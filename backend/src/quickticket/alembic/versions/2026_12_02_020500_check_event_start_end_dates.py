"""Check event start/end dates.

Revision ID: 2376a3c64583
Revises: d96f5f534c48
Create Date: 2026-12-02 02:05:00.754174+00:00

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "2376a3c64583"
down_revision: str | Sequence[str] | None = "d96f5f534c48"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("event", schema=None) as batch_op:
        batch_op.create_check_constraint(
            "starts_at_before_ends_at",
            "starts_at <= ends_at",
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("event", schema=None) as batch_op:
        batch_op.drop_constraint("ck_event_starts_at_before_ends_at")
