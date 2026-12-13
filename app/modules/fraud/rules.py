from datetime import timedelta
from typing import Protocol

from app.modules.fraud.context import FraudContext
from app.shared.ports.fraud_port import FraudCheckResult


class FraudRule(Protocol):

    def check(self, context: FraudContext) -> FraudCheckResult:
        ...


class BlockedAccountRule:

    def check(self, context: FraudContext) -> FraudCheckResult:

        user = context.user
        now = context.now

        if user.status.lower() != "blocked":
            return FraudCheckResult(passed=True)

        if user.blocked_until is None:
            return FraudCheckResult(
                passed=False,
                reason=user.block_reason or "Customer account is blocked.",
            )

        blocked_until = user.blocked_until

        if blocked_until.tzinfo is None:
            blocked_until = blocked_until.replace(tzinfo=now.tzinfo)

        if now < blocked_until:
            return FraudCheckResult(
                passed=False,
                reason=user.block_reason
                or "Customer account is temporarily blocked.",
            )

        user.status = "active"
        user.blocked_until = None
        user.block_reason = None

        return FraudCheckResult(passed=True)


class SingleAmountRule:

    def check(self, context: FraudContext) -> FraudCheckResult:

        total_amount = context.total_amount
        config = context.config

        if total_amount < config.min_single_payment:
            return FraudCheckResult(
                passed=False,
                reason=(
                    f"Payment amount {total_amount} is below "
                    f"minimum limit {config.min_single_payment}."
                ),
            )

        if total_amount > config.max_single_payment:
            return FraudCheckResult(
                passed=False,
                reason=(
                    f"Payment amount {total_amount} exceeds "
                    f"maximum limit {config.max_single_payment}."
                ),
            )

        return FraudCheckResult(passed=True)


class DailyLimitRule:

    def check(self, context: FraudContext) -> FraudCheckResult:

        if context.user.verification_level.lower() == "verified":
            daily_limit = context.config.verified_daily_limit
        else:
            daily_limit = context.config.basic_daily_limit

        total_today = context.spent_today + context.total_amount

        if total_today > daily_limit:
            return FraudCheckResult(
                passed=False,
                reason=f"Daily payment limit ({daily_limit}) exceeded.",
            )

        return FraudCheckResult(passed=True)


class VelocityRule:

    def check(self, context: FraudContext) -> FraudCheckResult:

        config = context.config

        if context.recent_count >= config.velocity_max_payments:

            context.user.status = "blocked"

            context.user.blocked_until = context.now + timedelta(
                minutes=config.velocity_block_minutes
            )

            context.user.block_reason = "Velocity limit exceeded"

            return FraudCheckResult(
                passed=False,
                reason="Too many payment attempts; account temporarily blocked.",
            )

        return FraudCheckResult(passed=True)