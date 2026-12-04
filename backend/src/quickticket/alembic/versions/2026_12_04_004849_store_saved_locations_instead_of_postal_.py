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

DEFAULT_LOCATION_COORDS = {"lat": 43.78560388276393, "lng": -79.2281157254843}
"""The coordinates assigned to addresses saved before this migration."""


def _join_non_empty(*columns: sa.ColumnElement[str]) -> sa.ColumnElement[str]:
    """Join non-empty string columns with commas."""
    expression = columns[0]
    for column in columns[1:]:
        expression = sa.case(
            (column == "", expression),
            (expression == "", column),
            else_=expression + ", " + column,
        )
    return expression


def upgrade() -> None:
    """Upgrade schema."""
    # Preserve the old postal address in the display name before dropping it.
    old_address = sa.table(
        "address",
        sa.column("line_1", sa.String(length=128)),
        sa.column("line_2", sa.String(length=128)),
        sa.column("city", sa.String(length=128)),
        sa.column("province", sa.String(length=128)),
        sa.column("postal_code", sa.String(length=128)),
    )
    op.execute(
        old_address.update().values(
            line_1=sa.func.substr(
                _join_non_empty(
                    old_address.c.line_1,
                    old_address.c.line_2,
                    old_address.c.city,
                    old_address.c.province,
                    old_address.c.postal_code,
                ),
                1,
                128,
            ),
        ),
    )

    with op.batch_alter_table("address", schema=None) as batch_op:
        batch_op.alter_column("line_1", new_column_name="display_name")
        batch_op.add_column(
            sa.Column(
                "location_coords",
                sa.JSON(none_as_null=True),
                nullable=True,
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

    # Existing addresses have no coordinates of their own, so they fall back to
    # the default location. Stored coordinates must match the Point model.
    #
    # NOTE: If an earlier attempt at this migration failed with
    # "table _alembic_tmp_address already exists", batch mode left its temporary
    # table behind. Reset the local database and run the migrations again:
    #
    #     rm quickticket.db
    #     uv run alembic upgrade head
    address = sa.table("address", sa.column("location_coords", sa.JSON(none_as_null=True)))
    op.execute(
        address.update()
        .where(address.c.location_coords.is_(None))
        .values(location_coords=DEFAULT_LOCATION_COORDS),
    )

    with op.batch_alter_table("address", schema=None) as batch_op:
        batch_op.alter_column(
            "location_coords",
            existing_type=sa.JSON(none_as_null=True),
            nullable=False,
        )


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
