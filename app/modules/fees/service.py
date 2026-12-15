import os
from datetime import datetime
from decimal import ROUND_CEILING, Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import true
from sqlalchemy.orm import Session

from app.modules.biller_catalog.models import (
    Biller,
    BillerService,
    FeeTier,
    Promotion,
)
from app.modules.fees.strategies import (
    FixedFeeStrategy,
    PercentageFeeStrategy,
    TieredFeeStrategy,
)
from app.shared.ports.fee_port import FeePort


class FeeService(FeePort):
    def __init__(self, db: Session):
        self.db = db

    def calculate_fee(
        self,
        biller_id: UUID,
        service_id: UUID,
        bill_amount: Decimal,
    ) -> Decimal:
        biller = self.db.get(Biller, str(biller_id))

        if biller is None or not biller.is_active:
            raise ValueError("Biller is not available")

        service = self.db.get(BillerService, str(service_id))

        if (
            service is None
            or not service.is_active
            or service.biller_id != biller.id
        ):
            raise ValueError("Service is not available")

        if self.has_active_promotion(biller_id):
            return Decimal("0.00")

        if biller.fee_type == "fixed":
            strategy = FixedFeeStrategy(biller.fixed_fee)
            return strategy.calculate(bill_amount)

        if biller.fee_type == "percentage":
            strategy = PercentageFeeStrategy(
                biller.percentage_rate,
                biller.min_fee,
            )
            return strategy.calculate(bill_amount)

        if biller.fee_type == "tiered":
            return self.calculate_tiered_fee(
                biller_id, bill_amount
            )

        raise ValueError("Unsupported fee type")

    def has_active_promotion(self, biller_id: UUID) -> bool:
        today = datetime.now(ZoneInfo("Africa/Cairo")).date()

        promotion = (
            self.db.query(Promotion)
            .filter(
                Promotion.biller_id == str(biller_id),
                Promotion.is_active == true(),
                Promotion.start_date <= today,
                Promotion.end_date >= today,
            )
            .first()
        )

        return promotion is not None

    def calculate_tiered_fee(
        self,
        biller_id: UUID,
        bill_amount: Decimal,
    ) -> Decimal:
        tiers = (
            self.db.query(FeeTier)
            .filter(FeeTier.biller_id == str(biller_id))
            .order_by(FeeTier.min_amount)
            .all()
        )

        tier_values = [
            (tier.min_amount, tier.max_amount, tier.fee_amount)
            for tier in tiers
        ]

        strategy = TieredFeeStrategy.from_tiers(tier_values)

        return strategy.calculate(bill_amount)

    def calculate_commission(
        self,
        fee_amount: Decimal,
        is_agent: bool,
    ) -> Decimal:
        if not is_agent:
            return Decimal("0.00")

        commission_rate = Decimal(
            os.getenv("AGENT_COMMISSION_RATE", "0.40")
        )

        return (fee_amount * commission_rate).quantize(
            Decimal("0.01"),
            rounding=ROUND_CEILING,
        )