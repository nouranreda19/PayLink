from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

from app.modules.fraud.rules import VelocityRule


def create_velocity_context(recent_count):
    context = Mock()

    context.now = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)
    context.recent_count = recent_count

    context.user.status = "active"
    context.user.blocked_until = None
    context.user.block_reason = None

    context.config.velocity_max_payments = 5
    context.config.velocity_window_seconds = 60
    context.config.velocity_block_minutes = 10

    return context


def test_first_payment_passes():
    context = create_velocity_context(0)

    result = VelocityRule().check(context)

    assert result.passed is True


def test_fifth_payment_passes():
    context = create_velocity_context(4)

    result = VelocityRule().check(context)

    assert result.passed is True
    assert context.user.status == "active"


def test_sixth_payment_is_rejected():
    context = create_velocity_context(5)

    result = VelocityRule().check(context)

    assert result.passed is False
    assert result.reason == (
        "Too many payment attempts; account temporarily blocked."
    )


def test_velocity_violation_blocks_account():
    context = create_velocity_context(5)

    VelocityRule().check(context)

    assert context.user.status == "blocked"
    assert context.user.block_reason == "Velocity limit exceeded"


def test_account_is_blocked_for_configured_duration():
    context = create_velocity_context(5)

    VelocityRule().check(context)

    assert context.user.blocked_until == (
        context.now + timedelta(minutes=10)
    )


def test_velocity_rule_uses_configured_payment_limit():
    context = create_velocity_context(3)
    context.config.velocity_max_payments = 3

    result = VelocityRule().check(context)

    assert result.passed is False


def test_velocity_rule_uses_configured_block_duration():
    context = create_velocity_context(5)
    context.config.velocity_block_minutes = 20

    VelocityRule().check(context)

    assert context.user.blocked_until == (
        context.now + timedelta(minutes=20)
    )