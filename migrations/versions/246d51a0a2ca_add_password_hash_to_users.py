"""Add password hash to users

Revision ID: 246d51a0a2ca
Revises: abb8a94bfba8
Create Date: 2026-12-10 19:47:15.812147

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "246d51a0a2ca"
down_revision: str | Sequence[str] | None = "abb8a94bfba8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add password_hash column to users."""
    op.add_column(
        "users",
        sa.Column("password_hash", sa.String(length=255), nullable=False),
    )


def downgrade() -> None:
    """Remove password_hash column from users."""
    op.drop_column("users", "password_hash")