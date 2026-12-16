from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from app.modules.payments.payment_history_adapter import (
    SqlAlchemyPaymentHistoryAdapter,
)
from app.modules.payments.state_machine import PaymentStatus
from tests.test_fraud.test_fraud_adapter import (
    add_payment,
    fraud_env,  # noqa: F401
)


def test_payment_history_total(fraud_env):  # noqa: F811
    db, _, _, user_id, _, _ = fraud_env
    now = datetime(2026, 12, 16, 12, tzinfo=UTC)

    add_payment(
        fraud_env,
        "100.00",
        PaymentStatus.COMPLETED,
        now,
    )

    add_payment(
        fraud_env,
        "200.00",
        PaymentStatus.UNKNOWN,
        now,
    )

    add_payment(
        fraud_env,
        "500.00",
        PaymentStatus.FAILED,
        now,
    )

    adapter = SqlAlchemyPaymentHistoryAdapter(db)

    result = adapter.get_total_amount(
        UUID(user_id),
        now - timedelta(days=1),
        now,
    )

    assert result == Decimal("300.00")


def test_payment_history_count(fraud_env):  # noqa: F811
    db, _, _, user_id, _, _ = fraud_env
    now = datetime(2026, 12, 16, 12, tzinfo=UTC)

    add_payment(
        fraud_env,
        "100.00",
        PaymentStatus.COMPLETED,
        now - timedelta(seconds=20),
    )

    add_payment(
        fraud_env,
        "100.00",
        PaymentStatus.REJECTED,
        now,
    )

    add_payment(
        fraud_env,
        "100.00",
        PaymentStatus.COMPLETED,
        now - timedelta(seconds=120),
    )

    adapter = SqlAlchemyPaymentHistoryAdapter(db)

    result = adapter.get_payment_count(
        UUID(user_id),
        now - timedelta(seconds=60),
        now,
    )

    assert result == 1

def test_fraud_adapter_accepts_payment_history_port(fraud_env):  # noqa: F811
    from unittest.mock import Mock

    from app.modules.payments.fraud_adapter import ConfigFraudAdapter
    from app.shared.ports.payment_history_port import PaymentHistoryPort

    db = fraud_env[0]

    history = Mock(spec=PaymentHistoryPort)

    adapter = ConfigFraudAdapter(
        db=db,
        clock=Mock(),
        config_service=Mock(),
        payment_history=history,
    )

    assert adapter.payment_history is history