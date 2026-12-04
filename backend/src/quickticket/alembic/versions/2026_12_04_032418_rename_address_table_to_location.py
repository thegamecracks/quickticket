"""Rename address table to location.

Revision ID: 2754d89c9cc2
Revises: baca18ee95bf
Create Date: 2026-12-04 03:24:18.616907+00:00

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "2754d89c9cc2"
down_revision: str | Sequence[str] | None = "baca18ee95bf"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.rename_table("address", "location")

    # The primary key must be renamed separately from its column so that batch
    # mode can match the constraint to the column it names. The remaining
    # constraints and indexes are renamed to follow the ORM's naming convention.
    with op.batch_alter_table("location", schema=None) as batch_op:
        batch_op.alter_column("address_id", new_column_name="location_id")

    with op.batch_alter_table("location", schema=None) as batch_op:
        batch_op.drop_constraint("pk_address", type_="primary")
        batch_op.create_primary_key(batch_op.f("pk_location"), ["location_id"])
        batch_op.drop_constraint("fk_address_user_id_users", type_="foreignkey")
        batch_op.create_foreign_key(
            batch_op.f("fk_location_user_id_users"),
            "users",
            ["user_id"],
            ["user_id"],
            ondelete="CASCADE",
        )
        batch_op.drop_index("ix_address_user_id")
        batch_op.create_index(batch_op.f("ix_location_user_id"), ["user_id"], unique=False)
        batch_op.drop_index("ix_address_created_at")
        batch_op.create_index(batch_op.f("ix_location_created_at"), ["created_at"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.rename_table("location", "address")

    with op.batch_alter_table("address", schema=None) as batch_op:
        batch_op.alter_column("location_id", new_column_name="address_id")

    with op.batch_alter_table("address", schema=None) as batch_op:
        batch_op.drop_constraint("pk_location", type_="primary")
        batch_op.create_primary_key(batch_op.f("pk_address"), ["address_id"])
        batch_op.drop_constraint("fk_location_user_id_users", type_="foreignkey")
        batch_op.create_foreign_key(
            batch_op.f("fk_address_user_id_users"),
            "users",
            ["user_id"],
            ["user_id"],
            ondelete="CASCADE",
        )
        batch_op.drop_index("ix_location_user_id")
        batch_op.create_index(batch_op.f("ix_address_user_id"), ["user_id"], unique=False)
        batch_op.drop_index("ix_location_created_at")
        batch_op.create_index(batch_op.f("ix_address_created_at"), ["created_at"], unique=False)
