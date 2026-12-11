from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.modules.accounts_wallet.models import User
from app.modules.payments.models import Payment
from app.modules.payments.state_machine import PaymentStatus
from app.shared.clock import Clock
from app.shared.config_service import ConfigService
from app.shared.ports.fraud_port import FraudCheckResult, FraudPort


class ConfigFraudAdapter(FraudPort):
    """Enforces account status, single/daily payment limits, and velocity rules from SystemConfig."""

    def __init__(
        self,
        db: Session,
        clock: Clock,
        config_service: ConfigService,
    ) -> None:
        self.db = db
        self.clock = clock
        self.config_service = config_service

    def check(
        self,
        customer_id: UUID,
        total_amount: Decimal,
    ) -> FraudCheckResult:
        now = self.clock.now()
        user = self.db.get(User, str(customer_id))
        if user is None:
            return FraudCheckResult(passed=False, reason="Customer account not found.")

        if user.status.lower() == "blocked":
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
                    reason=user.block_reason or "Customer account is temporarily blocked.",
                )
            user.status = "active"
            user.blocked_until = None
            user.block_reason = None

        try:
            config = self.config_service.get_config()
        except ValueError:
            config = self.config_service.initialize_config(idempotency_retention_hours=24)

        if total_amount < config.min_single_payment:
            return FraudCheckResult(
                passed=False,
                reason=f"Payment amount {total_amount} is below minimum limit {config.min_single_payment}.",
            )

        if total_amount > config.max_single_payment:
            return FraudCheckResult(
                passed=False,
                reason=f"Payment amount {total_amount} exceeds maximum limit {config.max_single_payment}.",
            )

        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        spent_today = self.db.query(
            func.coalesce(func.sum(Payment.total_amount), Decimal("0.00"))
        ).filter(
            Payment.customer_id == str(customer_id),
            Payment.created_at >= day_start,
            Payment.state.in_(
                [
                    PaymentStatus.FUNDS_HELD.value,
                    PaymentStatus.SENT_TO_BILLER.value,
                    PaymentStatus.UNKNOWN.value,
                    PaymentStatus.COMPLETED.value,
                ]
            ),
        ).scalar() or Decimal("0.00")

        daily_limit = (
            config.verified_daily_limit
            if user.verification_level.lower() == "verified"
            else config.basic_daily_limit
        )
        if Decimal(str(spent_today)) + total_amount > daily_limit:
            return FraudCheckResult(
                passed=False,
                reason=f"Daily payment limit ({daily_limit}) exceeded.",
            )

        window_start = now - timedelta(seconds=config.velocity_window_seconds)
        recent_count = (
            self.db.query(func.count(Payment.id))
            .filter(
                Payment.customer_id == str(customer_id),
                Payment.created_at >= window_start,
            )
            .scalar()
            or 0
        )
        if recent_count >= config.velocity_max_payments:
            user.status = "blocked"
            user.blocked_until = now + timedelta(minutes=config.velocity_block_minutes)
            user.block_reason = "Velocity limit exceeded"
            self.db.commit()
            return FraudCheckResult(
                passed=False,
                reason="Too many payment attempts; account temporarily blocked.",
            )

        return FraudCheckResult(passed=True)