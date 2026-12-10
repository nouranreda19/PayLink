"""merge audit and catalog migrations

Revision ID: 472611b5c0ad
Revises: bc12981b88ae, e0f0022be90a
Create Date: 2026-12-10 02:42:48.295427

"""
from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = '472611b5c0ad'
down_revision: str | Sequence[str] | None = ('bc12981b88ae', 'e0f0022be90a')
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""


def downgrade() -> None:
    """Downgrade schema."""
