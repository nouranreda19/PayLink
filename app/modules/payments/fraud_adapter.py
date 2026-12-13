from datetime import UTC, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.modules.accounts_wallet.models import User
from app.modules.fraud.chain import FraudChain
from app.modules.fraud.context import FraudContext
from app.modules.fraud.rules import (
    BlockedAccountRule,
    DailyLimitRule,
    SingleAmountRule,
    VelocityRule,
)
from app.modules.payments.models import Payment
from app.modules.payments.state_machine import PaymentStatus
from app.shared.clock import Clock
from app.shared.config_service import ConfigService
from app.shared.ports.fraud_port import FraudCheckResult, FraudPort


class ConfigFraudAdapter(FraudPort):

    def __init__(
        self,
        db: Session,
        clock: Clock,
        config_service: ConfigService,
    ) -> None:
        self.db = db
        self.clock = clock
        self.config_service = config_service

        self.chain = FraudChain([
            BlockedAccountRule(),
            SingleAmountRule(),
            DailyLimitRule(),
            VelocityRule(),
        ])

    def check(
        self,
        customer_id: UUID,
        total_amount: Decimal,
    ) -> FraudCheckResult:

        now = self.clock.now()
        user = self.db.get(User, str(customer_id))

        if user is None:
            return FraudCheckResult(
                passed=False,
                reason="Customer account not found.",
            )

        try:
            config = self.config_service.get_config()
        except ValueError:
            config = self.config_service.initialize_config(
                idempotency_retention_hours=24
            )

        cairo_now = now.astimezone(ZoneInfo("Africa/Cairo"))

        day_start = cairo_now.replace(
            hour=0,
            minute=0,
            second=0,
            microsecond=0,
        ).astimezone(UTC)

        eligible_states = [
            PaymentStatus.FUNDS_HELD.value,
            PaymentStatus.SENT_TO_BILLER.value,
            PaymentStatus.UNKNOWN.value,
            PaymentStatus.COMPLETED.value,
        ]

        spent_today = (
            self.db.query(
                func.coalesce(
                    func.sum(Payment.total_amount),
                    Decimal("0.00"),
                )
            )
            .filter(
                Payment.customer_id == str(customer_id),
                Payment.created_at >= day_start,
                Payment.created_at <= now,
                Payment.state.in_(eligible_states),
            )
            .scalar()
            or Decimal("0.00")
        )

        window_start = now - timedelta(
            seconds=config.velocity_window_seconds
        )

        recent_count = (
            self.db.query(func.count(Payment.id))
            .filter(
                Payment.customer_id == str(customer_id),
                Payment.created_at >= window_start,
                Payment.created_at <= now,
                Payment.state.in_(eligible_states),
            )
            .scalar()
            or 0
        )

        context = FraudContext(
            customer_id=customer_id,
            total_amount=total_amount,
            user=user,
            now=now,
            config=config,
            spent_today=Decimal(str(spent_today)),
            recent_count=recent_count,
        )

        result = self.chain.check(context)

        self.db.flush()

        return result