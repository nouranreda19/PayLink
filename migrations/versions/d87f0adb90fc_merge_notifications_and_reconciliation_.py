
"""Merge notifications and reconciliation migration heads."""

from collections.abc import Sequence

# Revision identifiers, used by Alembic.
revision: str = "d87f0adb90fc"
down_revision: str | Sequence[str] | None = (
    "5993d9f012ef",
    "d1d004540185",
)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""


def downgrade() -> None:
    """Downgrade schema."""
