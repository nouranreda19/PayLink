from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock

from app.modules.fraud.rules import (
    BlockedAccountRule,
    DailyLimitRule,
    SingleAmountRule,
)

# Blocked Account Rule Tests


def create_context(status="active", blocked_until=None, block_reason=None):
    context = Mock()

    context.now = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)
    context.user.status = status
    context.user.blocked_until = blocked_until
    context.user.block_reason = block_reason

    return context


def test_active_account_passes():
    context = create_context()

    result = BlockedAccountRule().check(context)

    assert result.passed is True


def test_permanently_blocked_account_is_rejected():
    context = create_context(
        status="blocked",
        block_reason="Account blocked by admin.",
    )

    result = BlockedAccountRule().check(context)

    assert result.passed is False
    assert result.reason == "Account blocked by admin."


def test_temporarily_blocked_account_is_rejected():
    context = create_context(status="blocked")
    context.user.blocked_until = context.now + timedelta(minutes=5)

    result = BlockedAccountRule().check(context)

    assert result.passed is False


def test_expired_block_is_removed():
    context = create_context(
        status="blocked",
        block_reason="Velocity limit exceeded",
    )

    context.user.blocked_until = context.now - timedelta(minutes=5)

    result = BlockedAccountRule().check(context)

    assert result.passed is True
    assert context.user.status == "active"
    assert context.user.blocked_until is None
    assert context.user.block_reason is None


# Single Amount Rule Tests


def create_amount_context(amount):
    context = Mock()

    context.total_amount = Decimal(amount)
    context.config.min_single_payment = Decimal("5.00")
    context.config.max_single_payment = Decimal("10000.00")

    return context


def test_amount_below_minimum_is_rejected():
    context = create_amount_context("4.99")

    result = SingleAmountRule().check(context)

    assert result.passed is False


def test_amount_equal_to_minimum_passes():
    context = create_amount_context("5.00")

    result = SingleAmountRule().check(context)

    assert result.passed is True


def test_valid_amount_passes():
    context = create_amount_context("500.00")

    result = SingleAmountRule().check(context)

    assert result.passed is True


def test_amount_equal_to_maximum_passes():
    context = create_amount_context("10000.00")

    result = SingleAmountRule().check(context)

    assert result.passed is True


def test_amount_above_maximum_is_rejected():
    context = create_amount_context("10000.01")

    result = SingleAmountRule().check(context)

    assert result.passed is False


def test_rule_uses_configured_limits():
    context = create_amount_context("50.00")
    context.config.min_single_payment = Decimal("100.00")

    result = SingleAmountRule().check(context)

    assert result.passed is False


# Daily Limit Rule Tests


def create_daily_context(level, spent, amount):
    context = Mock()

    context.user.verification_level = level
    context.spent_today = Decimal(spent)
    context.total_amount = Decimal(amount)

    context.config.basic_daily_limit = Decimal("5000.00")
    context.config.verified_daily_limit = Decimal("30000.00")

    return context


def test_basic_customer_within_daily_limit():
    context = create_daily_context("basic", "4000", "500")

    result = DailyLimitRule().check(context)

    assert result.passed is True


def test_basic_customer_reaches_daily_limit():
    context = create_daily_context("basic", "4500", "500")

    result = DailyLimitRule().check(context)

    assert result.passed is True


def test_basic_customer_exceeds_daily_limit():
    context = create_daily_context("basic", "4500", "600")

    result = DailyLimitRule().check(context)

    assert result.passed is False


def test_verified_customer_within_daily_limit():
    context = create_daily_context("verified", "20000", "5000")

    result = DailyLimitRule().check(context)

    assert result.passed is True


def test_verified_customer_reaches_daily_limit():
    context = create_daily_context("verified", "25000", "5000")

    result = DailyLimitRule().check(context)

    assert result.passed is True


def test_verified_customer_exceeds_daily_limit():
    context = create_daily_context("verified", "29000", "2000")

    result = DailyLimitRule().check(context)

    assert result.passed is False


def test_daily_rule_uses_configured_limit():
    context = create_daily_context("basic", "1500", "600")
    context.config.basic_daily_limit = Decimal(2000)

    result = DailyLimitRule().check(context)

    assert result.passed is False