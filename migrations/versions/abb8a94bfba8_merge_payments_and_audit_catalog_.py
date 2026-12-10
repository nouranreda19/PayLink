"""merge payments and audit catalog migrations

Revision ID: abb8a94bfba8
Revises: 472611b5c0ad, f77a4846773e
Create Date: 2026-12-10 15:32:32.663868

"""
from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = 'abb8a94bfba8'
down_revision: str | Sequence[str] | None = ('472611b5c0ad', 'f77a4846773e')
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""


def downgrade() -> None:
    """Downgrade schema."""
