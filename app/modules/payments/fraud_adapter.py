from datetime import UTC, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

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
from app.modules.payments.payment_history_adapter import (
    SqlAlchemyPaymentHistoryAdapter,
)
from app.shared.clock import Clock
from app.shared.config_service import ConfigService
from app.shared.ports.fraud_port import FraudCheckResult, FraudPort
from app.shared.ports.payment_history_port import PaymentHistoryPort


class ConfigFraudAdapter(FraudPort):

    def __init__(
        self,
        db: Session,
        clock: Clock,
        config_service: ConfigService,
        payment_history: PaymentHistoryPort | None = None,
    ) -> None:
        self.db = db
        self.clock = clock
        self.config_service = config_service

        self.payment_history = (
            payment_history
            if payment_history is not None
            else SqlAlchemyPaymentHistoryAdapter(db)
        )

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

        spent_today = self.payment_history.get_total_amount(
            customer_id,
            day_start,
            now,
        )

        window_start = now - timedelta(
            seconds=config.velocity_window_seconds
        )

        recent_count = self.payment_history.get_payment_count(
            customer_id,
            window_start,
            now,
        )

        context = FraudContext(
            customer_id=customer_id,
            total_amount=total_amount,
            user=user,
            now=now,
            config=config,
            spent_today=spent_today,
            recent_count=recent_count,
        )

        result = self.chain.check(context)

        self.db.flush()

        return result