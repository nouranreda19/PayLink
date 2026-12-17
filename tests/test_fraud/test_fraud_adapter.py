from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from app.modules.accounts_wallet.models import User
from app.modules.payments.fraud_adapter import ConfigFraudAdapter
from app.modules.payments.models import Payment
from app.modules.payments.state_machine import PaymentStatus
from tests.payments.test_real_adapters_integration import _setup_env


@pytest.fixture
def fraud_env():
    db, clock, config_service, user_id, biller_id, service_id = _setup_env()

    adapter = ConfigFraudAdapter(
        db=db,
        clock=clock,
        config_service=config_service,
    )

    yield db, clock, adapter, user_id, biller_id, service_id

    engine = db.get_bind()
    db.close()
    engine.dispose()


def add_payment(env, amount, state, created_at):
    db, _, _, user_id, biller_id, service_id = env

    payment = Payment(
        id=str(uuid4()),
        reference=str(uuid4()),
        idempotency_key=str(uuid4()),
        request_hash="test-hash",
        customer_id=user_id,
        biller_id=biller_id,
        service_id=service_id,
        customer_inputs={},
        bill_amount=Decimal(amount),
        service_fee=Decimal("0.00"),
        total_amount=Decimal(amount),
        agent_commission=Decimal("0.00"),
        state=state.value,
        created_at=created_at,
        updated_at=created_at,
    )

    db.add(payment)
    db.commit()


def test_daily_limit_uses_cairo_day(fraud_env):
    _, clock, adapter, user_id, _, _ = fraud_env

    clock._current = datetime(
        2026, 12, 13, 0, 30, tzinfo=UTC
    )

    add_payment(
        fraud_env,
        "4500",
        PaymentStatus.COMPLETED,
        datetime(2026, 12, 12, 23, 0, tzinfo=UTC),
    )

    result = adapter.check(
        UUID(user_id),
        Decimal(600),
    )

    assert result.passed is False
    assert "Daily payment limit" in result.reason


def test_previous_cairo_day_is_excluded(fraud_env):
    _, clock, adapter, user_id, _, _ = fraud_env

    clock._current = datetime(
        2026, 12, 13, 0, 30, tzinfo=UTC
    )

    add_payment(
        fraud_env,
        "4500",
        PaymentStatus.COMPLETED,
        datetime(2026, 12, 12, 21, 0, tzinfo=UTC),
    )

    result = adapter.check(
        UUID(user_id),
        Decimal(600),
    )

    assert result.passed is True


@pytest.mark.parametrize(
    "state",
    [
        PaymentStatus.REJECTED,
        PaymentStatus.FAILED,
        PaymentStatus.REFUNDED,
        PaymentStatus.INITIATED,
    ],
)
def test_ineligible_payments_do_not_count(fraud_env, state):
    _, clock, adapter, user_id, _, _ = fraud_env

    for _ in range(5):
        add_payment(
            fraud_env,
            "1000",
            state,
            clock.now(),
        )

    result = adapter.check(
        UUID(user_id),
        Decimal(100),
    )

    assert result.passed is True


def test_held_funds_count_towards_daily_limit(fraud_env):
    _, clock, adapter, user_id, _, _ = fraud_env

    add_payment(
        fraud_env,
        "4500",
        PaymentStatus.FUNDS_HELD,
        clock.now(),
    )

    result = adapter.check(
        UUID(user_id),
        Decimal(600),
    )

    assert result.passed is False


def test_fifth_payment_passes(fraud_env):
    _, clock, adapter, user_id, _, _ = fraud_env

    for _ in range(4):
        add_payment(
            fraud_env,
            "100",
            PaymentStatus.COMPLETED,
            clock.now(),
        )

    result = adapter.check(
        UUID(user_id),
        Decimal(100),
    )

    assert result.passed is True


def test_sixth_payment_blocks_account(fraud_env):
    db, clock, adapter, user_id, _, _ = fraud_env

    for _ in range(5):
        add_payment(
            fraud_env,
            "100",
            PaymentStatus.COMPLETED,
            clock.now(),
        )

    result = adapter.check(
        UUID(user_id),
        Decimal(100),
    )

    assert result.passed is False

    db.commit()
    db.expire_all()

    user = db.get(User, user_id)

    assert user.status == "blocked"
    assert user.block_reason == "Velocity limit exceeded"

    blocked_until = user.blocked_until

    if blocked_until.tzinfo is None:
        blocked_until = blocked_until.replace(tzinfo=UTC)

    assert blocked_until == (
        clock.now() + timedelta(minutes=10)
    )


def test_payments_outside_velocity_window_are_excluded(fraud_env):
    _, clock, adapter, user_id, _, _ = fraud_env

    for _ in range(5):
        add_payment(
            fraud_env,
            "100",
            PaymentStatus.COMPLETED,
            clock.now() - timedelta(seconds=61),
        )

    result = adapter.check(
        UUID(user_id),
        Decimal(100),
    )

    assert result.passed is True


def test_expired_block_is_removed_from_database(fraud_env):
    db, clock, adapter, user_id, _, _ = fraud_env

    user = db.get(User, user_id)

    user.status = "blocked"
    user.block_reason = "Velocity limit exceeded"
    user.blocked_until = clock.now() - timedelta(minutes=1)

    db.commit()

    result = adapter.check(
        UUID(user_id),
        Decimal(100),
    )

    assert result.passed is True

    db.commit()
    db.expire_all()

    user = db.get(User, user_id)

    assert user.status == "active"
    assert user.blocked_until is None
    assert user.block_reason is None

def test_support_blocked_account_is_rejected_with_reason(fraud_env):
    db, _, adapter, user_id, _, _ = fraud_env

    user = db.get(User, user_id)
    user.status = "BLOCKED"
    user.blocked_until = None
    user.block_reason = "Suspicious activity"

    db.commit()

    result = adapter.check(
        UUID(user_id),
        Decimal("100.00"),
    )

    assert result.passed is False
    assert result.reason == "Suspicious activity"