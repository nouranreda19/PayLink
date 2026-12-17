
"""merge reconciliation and notifications migrations

Revision ID: 3b3ba9a4dd12
Revises: d1d004540185, 5993d9f012ef
Create Date: 2026-12-16 00:18:25.952010
"""

from collections.abc import Sequence

# Revision identifiers, used by Alembic.
revision: str = "3b3ba9a4dd12"
down_revision: str | Sequence[str] | None = (
    "d1d004540185",
    "5993d9f012ef",
)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""


def downgrade() -> None:
    """Downgrade schema."""
