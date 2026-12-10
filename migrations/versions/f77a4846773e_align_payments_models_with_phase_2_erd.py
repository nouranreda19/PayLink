
"""Align payments tables with Phase 2 models without dropping legacy data.

Revision ID: f77a4846773e
Revises: e0f0022be90a
Create Date: 2026-12-10 01:40:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f77a4846773e"
down_revision: str | Sequence[str] | None = "e0f0022be90a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _check_legacy_payment_data() -> None:
    """Stop rather than guess when legacy records cannot be migrated."""
    bind = op.get_bind()

    checks = [
        (
            """
            SELECT COUNT(*)
            FROM payments p
            OUTER APPLY (
                SELECT COUNT(*) AS matches
                FROM idempotency_keys k
                WHERE k.payment_reference = p.reference
            ) x
            WHERE x.matches <> 1
            """,
            "Every existing payment must have exactly one matching idempotency key.",
        ),
        (
            """
            SELECT COUNT(*)
            FROM payments p
            OUTER APPLY (
                SELECT COUNT(*) AS matches
                FROM biller_services s
                WHERE s.biller_id = p.biller_id
                  AND s.code = p.service_code
            ) x
            WHERE x.matches <> 1
            """,
            "Every existing payment must match exactly one biller service.",
        ),
        (
            """
            SELECT COUNT(*)
            FROM payments p
            LEFT JOIN users u ON u.id = p.customer_id
            WHERE u.id IS NULL
            """,
            "Some payments reference customers that do not exist.",
        ),
        (
            """
            SELECT COUNT(*)
            FROM payments p
            LEFT JOIN billers b ON b.id = p.biller_id
            WHERE b.id IS NULL
            """,
            "Some payments reference billers that do not exist.",
        ),
        (
            """
            SELECT COUNT(*)
            FROM payments p
            LEFT JOIN users u ON u.id = p.agent_id
            WHERE p.agent_id IS NOT NULL AND u.id IS NULL
            """,
            "Some payments reference agents that do not exist.",
        ),
    ]

    for query, message in checks:
        count = bind.execute(sa.text(query)).scalar_one()
        if count:
            raise RuntimeError(f"{message} Problematic rows: {count}")


def upgrade() -> None:
    """Upgrade the existing schema without dropping legacy tables."""

    _check_legacy_payment_data()

    # Add the new Payment columns as nullable first.
    op.add_column(
        "payments",
        sa.Column("idempotency_key", sa.String(128), nullable=True),
    )
    op.add_column(
        "payments",
        sa.Column("request_hash", sa.String(64), nullable=True),
    )
    op.add_column(
        "payments",
        sa.Column("service_id", sa.String(36), nullable=True),
    )
    op.add_column(
        "payments",
        sa.Column("customer_inputs", sa.JSON(), nullable=True),
    )
    op.add_column(
        "payments",
        sa.Column("service_fee", sa.Numeric(12, 2), nullable=True),
    )
    op.add_column(
        "payments",
        sa.Column("agent_commission", sa.Numeric(12, 2), nullable=True),
    )
    op.add_column(
        "payments",
        sa.Column("state", sa.String(32), nullable=True),
    )
    op.add_column(
        "payments",
        sa.Column("unknown_since", sa.DateTime(timezone=True), nullable=True),
    )

    # Backfill the new columns from the legacy schema.
    op.execute(
        """
        UPDATE p
        SET
            p.idempotency_key = k.[key],
            p.request_hash = k.request_hash,
            p.service_id = s.id,
            p.customer_inputs = p.input_fields,
            p.service_fee = p.fee_amount,
            p.agent_commission = p.commission_amount,
            p.state = p.status,
            p.unknown_since = p.unknown_entered_at
        FROM payments p
        INNER JOIN idempotency_keys k
            ON k.payment_reference = p.reference
        INNER JOIN biller_services s
            ON s.biller_id = p.biller_id
           AND s.code = p.service_code
        """
    )

    # The new model requires these fields.
    for column, column_type in [
        ("idempotency_key", sa.String(128)),
        ("request_hash", sa.String(64)),
        ("service_id", sa.String(36)),
        ("customer_inputs", sa.JSON()),
        ("service_fee", sa.Numeric(12, 2)),
        ("agent_commission", sa.Numeric(12, 2)),
        ("state", sa.String(32)),
    ]:
        op.alter_column(
            "payments",
            column,
            existing_type=column_type,
            nullable=False,
        )

    # Keep the old columns and their data, but allow new Payment records
    # to be inserted without legacy-only values.
    for column, column_type in [
        ("inquiry_id", sa.String(36)),
        ("wallet_id", sa.String(36)),
        ("biller_code", sa.String(50)),
        ("service_code", sa.String(50)),
        ("input_fields", sa.JSON()),
        ("fee_amount", sa.Numeric(12, 2)),
        ("commission_amount", sa.Numeric(12, 2)),
        ("status", sa.String(32)),
    ]:
        op.alter_column(
            "payments",
            column,
            existing_type=column_type,
            nullable=True,
        )

    # The old inquiry relationship is retained, but inquiry_id is nullable.
    # Preserve the ledger_entries -> payments relationship.
    op.create_foreign_key(
        "FK_payments_customer_users",
        "payments",
        "users",
        ["customer_id"],
        ["id"],
    )
    op.create_foreign_key(
        "FK_payments_agent_users",
        "payments",
        "users",
        ["agent_id"],
        ["id"],
    )
    op.create_foreign_key(
        "FK_payments_biller_billers",
        "payments",
        "billers",
        ["biller_id"],
        ["id"],
    )
    op.create_foreign_key(
        "FK_payments_service_biller_services",
        "payments",
        "biller_services",
        ["service_id"],
        ["id"],
    )

    op.create_index(
        "ix_payments_idempotency_key",
        "payments",
        ["idempotency_key"],
        unique=True,
    )
    op.create_index(
        "ix_payments_agent_id",
        "payments",
        ["agent_id"],
        unique=False,
    )
    op.create_index(
        "ix_payments_biller_id",
        "payments",
        ["biller_id"],
        unique=False,
    )
    op.create_index(
        "ix_payments_service_id",
        "payments",
        ["service_id"],
        unique=False,
    )
    op.create_index(
        "ix_payments_state",
        "payments",
        ["state"],
        unique=False,
    )

    # Preserve existing payment history.
    op.add_column(
        "payment_state_history",
        sa.Column("triggered_by", sa.String(64), nullable=True),
    )
    op.execute(
        "UPDATE payment_state_history "
        "SET triggered_by = 'LEGACY' "
        "WHERE triggered_by IS NULL"
    )
    op.alter_column(
        "payment_state_history",
        "triggered_by",
        existing_type=sa.String(64),
        nullable=False,
    )

    op.alter_column(
        "payment_state_history",
        "from_state",
        existing_type=sa.String(32),
        nullable=True,
    )

    op.alter_column(
        "payment_state_history",
        "created_at",
        new_column_name="changed_at",
        existing_type=sa.DateTime(timezone=True),
        type_=sa.DateTime(timezone=True),
        existing_nullable=False,
    )

    # Create the new callback table.
    op.create_table(
        "biller_callbacks",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("payment_id", sa.String(36), nullable=False),
        sa.Column("external_ref", sa.String(128), nullable=False),
        sa.Column("raw_status", sa.String(64), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("is_duplicate", sa.Boolean(), nullable=False),
        sa.Column("is_conflicting", sa.Boolean(), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payments.id"],
            name="FK_biller_callbacks_payments",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_biller_callbacks_payment_id",
        "biller_callbacks",
        ["payment_id"],
        unique=False,
    )


def downgrade() -> None:
    """Reverse the schema changes when legacy data permits it."""

    bind = op.get_bind()

    # New Payment records do not populate the old mandatory columns.
    # Do not silently lose the ability to downgrade safely.
    legacy_columns = [
        "inquiry_id",
        "wallet_id",
        "biller_code",
        "service_code",
        "input_fields",
        "fee_amount",
        "commission_amount",
        "status",
    ]

    null_conditions = " OR ".join(
        f"[{column}] IS NULL" for column in legacy_columns
    )

    count = bind.execute(
        sa.text(
            f"SELECT COUNT(*) FROM payments WHERE {null_conditions}"
        )
    ).scalar_one()

    if count:
        raise RuntimeError(
            "Cannot downgrade safely: some payments were created using "
            "the new schema and do not contain required legacy values."
        )

    history_nulls = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM payment_state_history "
            "WHERE from_state IS NULL"
        )
    ).scalar_one()

    if history_nulls:
        raise RuntimeError(
            "Cannot downgrade safely: payment history contains NULL from_state."
        )

    op.drop_index(
        "ix_biller_callbacks_payment_id",
        table_name="biller_callbacks",
    )
    op.drop_table("biller_callbacks")

    op.alter_column(
        "payment_state_history",
        "changed_at",
        new_column_name="created_at",
        existing_type=sa.DateTime(timezone=True),
        type_=sa.DateTime(timezone=True),
        existing_nullable=False,
    )
    op.alter_column(
        "payment_state_history",
        "from_state",
        existing_type=sa.String(32),
        nullable=False,
    )
    op.drop_column("payment_state_history", "triggered_by")

    op.drop_index("ix_payments_state", table_name="payments")
    op.drop_index("ix_payments_service_id", table_name="payments")
    op.drop_index("ix_payments_biller_id", table_name="payments")
    op.drop_index("ix_payments_agent_id", table_name="payments")
    op.drop_index("ix_payments_idempotency_key", table_name="payments")

    op.drop_constraint(
        "FK_payments_service_biller_services",
        "payments",
        type_="foreignkey",
    )
    op.drop_constraint(
        "FK_payments_biller_billers",
        "payments",
        type_="foreignkey",
    )
    op.drop_constraint(
        "FK_payments_agent_users",
        "payments",
        type_="foreignkey",
    )
    op.drop_constraint(
        "FK_payments_customer_users",
        "payments",
        type_="foreignkey",
    )

    for column in [
        "unknown_since",
        "state",
        "agent_commission",
        "service_fee",
        "customer_inputs",
        "service_id",
        "request_hash",
        "idempotency_key",
    ]:
        op.drop_column("payments", column)

    for column, column_type in [
        ("inquiry_id", sa.String(36)),
        ("wallet_id", sa.String(36)),
        ("biller_code", sa.String(50)),
        ("service_code", sa.String(50)),
        ("input_fields", sa.JSON()),
        ("fee_amount", sa.Numeric(12, 2)),
        ("commission_amount", sa.Numeric(12, 2)),
        ("status", sa.String(32)),
    ]:
        op.alter_column(
            "payments",
            column,
            existing_type=column_type,
            nullable=False,
        )
