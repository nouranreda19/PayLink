"""add settlement files and reconciliation items

Revision ID: d1d004540185
Revises: 246d51a0a2ca
Create Date: 2026-12-14 19:49:50.248889
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d1d004540185"
down_revision: str | Sequence[str] | None = "246d51a0a2ca"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""

    op.create_table(
        "settlement_files",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("biller_id", sa.String(36), nullable=False),
        sa.Column("settlement_date", sa.Date(), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["biller_id"], ["billers.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_settlement_files_biller_id",
        "settlement_files",
        ["biller_id"],
        unique=False,
    )

    op.create_table(
        "reconciliation_items",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("settlement_file_id", sa.String(36), nullable=False),
        sa.Column("payment_id", sa.String(36), nullable=True),
        sa.Column("payment_reference", sa.String(64), nullable=False),
        sa.Column("file_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("file_status", sa.String(64), nullable=True),
        sa.Column("paylink_state", sa.String(32), nullable=True),
        sa.Column("resolution_status", sa.String(32), nullable=False),
        sa.Column("notes", sa.String(500), nullable=True),
        sa.ForeignKeyConstraint(["payment_id"], ["payments.id"]),
        sa.ForeignKeyConstraint(
            ["settlement_file_id"],
            ["settlement_files.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_reconciliation_items_payment_id",
        "reconciliation_items",
        ["payment_id"],
        unique=False,
    )

    op.create_index(
        "ix_reconciliation_items_payment_reference",
        "reconciliation_items",
        ["payment_reference"],
        unique=False,
    )

    op.create_index(
        "ix_reconciliation_items_settlement_file_id",
        "reconciliation_items",
        ["settlement_file_id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""

    op.drop_index(
        "ix_reconciliation_items_settlement_file_id",
        table_name="reconciliation_items",
    )

    op.drop_index(
        "ix_reconciliation_items_payment_reference",
        table_name="reconciliation_items",
    )

    op.drop_index(
        "ix_reconciliation_items_payment_id",
        table_name="reconciliation_items",
    )

    op.drop_table("reconciliation_items")

    op.drop_index(
        "ix_settlement_files_biller_id",
        table_name="settlement_files",
    )

    op.drop_table("settlement_files")