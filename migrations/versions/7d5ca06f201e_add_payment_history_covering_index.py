"""Add payment history covering index.

Revision ID: 7d5ca06f201e
Revises: d87f0adb90fc
"""

from collections.abc import Sequence

from alembic import op

# Revision identifiers, used by Alembic.
revision: str = "7d5ca06f201e"
down_revision: str | Sequence[str] | None = "d87f0adb90fc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add covering index for fraud payment history queries."""
    op.create_index(
        "ix_payments_customer_created_at",
        "payments",
        ["customer_id", "created_at"],
        unique=False,
        mssql_include=["state", "total_amount", "id"],
    )


def downgrade() -> None:
    """Remove the payment history covering index."""
    op.drop_index(
        "ix_payments_customer_created_at",
        table_name="payments",
    )