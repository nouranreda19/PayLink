"""align payments models with phase 2 erd

Revision ID: f77a4846773e
Revises: e0f0022be90a
Create Date: 2026-12-10 01:40:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f77a4846773e"
down_revision: str | Sequence[str] | None = "e0f0022be90a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_table("payment_state_history")
    op.drop_table("payments")
    op.drop_table("idempotency_keys")
    op.drop_table("bill_inquiries")

    op.create_table(
        "payments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("reference", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("customer_id", sa.String(length=36), nullable=False),
        sa.Column("agent_id", sa.String(length=36), nullable=True),
        sa.Column("biller_id", sa.String(length=36), nullable=False),
        sa.Column("service_id", sa.String(length=36), nullable=False),
        sa.Column("customer_inputs", sa.JSON(), nullable=False),
        sa.Column("bill_amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("service_fee", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("total_amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("agent_commission", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("unknown_since", sa.DateTime(), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["agent_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["biller_id"], ["billers.id"]),
        sa.ForeignKeyConstraint(["customer_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["service_id"], ["biller_services.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_payments_agent_id", "payments", ["agent_id"], unique=False)
    op.create_index("ix_payments_biller_id", "payments", ["biller_id"], unique=False)
    op.create_index("ix_payments_customer_id", "payments", ["customer_id"], unique=False)
    op.create_index("ix_payments_idempotency_key", "payments", ["idempotency_key"], unique=True)
    op.create_index("ix_payments_reference", "payments", ["reference"], unique=True)
    op.create_index("ix_payments_service_id", "payments", ["service_id"], unique=False)
    op.create_index("ix_payments_state", "payments", ["state"], unique=False)

    op.create_table(
        "payment_state_history",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("payment_id", sa.String(length=36), nullable=False),
        sa.Column("from_state", sa.String(length=32), nullable=True),
        sa.Column("to_state", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("triggered_by", sa.String(length=64), nullable=False),
        sa.Column("changed_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["payment_id"], ["payments.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_payment_state_history_payment_id",
        "payment_state_history",
        ["payment_id"],
        unique=False,
    )

    op.create_table(
        "biller_callbacks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("payment_id", sa.String(length=36), nullable=False),
        sa.Column("external_ref", sa.String(length=128), nullable=False),
        sa.Column("raw_status", sa.String(length=64), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("is_duplicate", sa.Boolean(), nullable=False),
        sa.Column("is_conflicting", sa.Boolean(), nullable=False),
        sa.Column("received_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["payment_id"], ["payments.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_biller_callbacks_payment_id",
        "biller_callbacks",
        ["payment_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_biller_callbacks_payment_id", table_name="biller_callbacks")
    op.drop_table("biller_callbacks")
    op.drop_index("ix_payment_state_history_payment_id", table_name="payment_state_history")
    op.drop_table("payment_state_history")
    op.drop_index("ix_payments_state", table_name="payments")
    op.drop_index("ix_payments_service_id", table_name="payments")
    op.drop_index("ix_payments_reference", table_name="payments")
    op.drop_index("ix_payments_idempotency_key", table_name="payments")
    op.drop_index("ix_payments_customer_id", table_name="payments")
    op.drop_index("ix_payments_biller_id", table_name="payments")
    op.drop_index("ix_payments_agent_id", table_name="payments")
    op.drop_table("payments")