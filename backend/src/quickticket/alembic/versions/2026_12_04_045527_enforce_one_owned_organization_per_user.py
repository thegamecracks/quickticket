"""Enforce one owned organization per user.

Revision ID: 73639b2d634f
Revises: 2754d89c9cc2
Create Date: 2026-12-04 04:55:27.999705+00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "73639b2d634f"
down_revision: str | Sequence[str] | None = "2754d89c9cc2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OWNER_PREDICATE = sa.text("(permissions & 1) = 1")
"""Matches members whose permissions include the OWNER bit."""


def upgrade() -> None:
    """Upgrade schema.

    ``create_organization`` checks whether the caller already owns an
    organization before inserting, but a check-then-insert is not atomic, so
    two concurrent creates could leave a user owning two. A partial unique
    index makes the invariant enforceable on both SQLite and PostgreSQL.

    This fails if the database already contains such a duplicate. Resolve the
    extra ownership rows (or reset a local SQLite database) before upgrading.
    """
    op.create_index(
        "uq_organization_member_user_id_owner",
        "organization_member",
        ["user_id"],
        unique=True,
        sqlite_where=OWNER_PREDICATE,
        postgresql_where=OWNER_PREDICATE,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "uq_organization_member_user_id_owner",
        table_name="organization_member",
    )
