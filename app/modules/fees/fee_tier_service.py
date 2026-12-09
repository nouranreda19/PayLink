from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.biller_catalog.models import Biller, FeeTier


class FeeTierService:
    def __init__(self, db: Session):
        self.db = db

    def replace_tiers(
        self,
        biller_id: UUID,
        tiers: list[tuple[Decimal, Decimal | None, Decimal]],
    ) -> list[FeeTier]:
        biller = self.db.get(Biller, str(biller_id))

        if biller is None or not biller.is_active:
            raise ValueError("Biller is not available")

        if biller.fee_type != "tiered":
            raise ValueError("Biller does not use tiered fees")

        self.validate_tiers(tiers)

        self.db.query(FeeTier).filter(FeeTier.biller_id == str(biller_id)).delete()

        new_tiers = []

        try:
            for min_amount, max_amount, fee_amount in tiers:
                tier = FeeTier(
                    biller_id=str(biller_id),
                    min_amount=min_amount,
                    max_amount=max_amount,
                    fee_amount=fee_amount,
                )

                self.db.add(tier)
                new_tiers.append(tier)

            self.db.commit()

        except Exception:
            self.db.rollback()
            raise

        for tier in new_tiers:
            self.db.refresh(tier)

        return new_tiers

    def list_tiers(self, biller_id: UUID) -> list[FeeTier]:
        return (
            self.db.query(FeeTier)
            .filter(FeeTier.biller_id == str(biller_id))
            .order_by(FeeTier.min_amount)
            .all()
        )

    def validate_tiers(
        self,
        tiers: list[tuple[Decimal, Decimal | None, Decimal]],
    ) -> None:
        if not tiers:
            raise ValueError("At least one fee tier is required")

        expected_min = Decimal("0.00")

        for index, (min_amount, max_amount, fee_amount) in enumerate(tiers):
            for amount in (min_amount, max_amount, fee_amount):
                if amount is not None:
                    if not amount.is_finite():
                        raise ValueError("Invalid monetary amount")

                    if amount != amount.quantize(Decimal("0.01")):
                        raise ValueError("Invalid monetary precision")

            if min_amount < 0 or fee_amount < 0:
                raise ValueError("Amounts cannot be negative")

            if min_amount != expected_min:
                raise ValueError("Fee tiers contain gaps or overlaps")

            if max_amount is None:
                if index != len(tiers) - 1:
                    raise ValueError("Only the last tier can be unlimited")

            else:
                if max_amount < min_amount:
                    raise ValueError("Invalid tier range")

                expected_min = max_amount + Decimal("0.01")

        if tiers[-1][1] is not None:
            raise ValueError("The last tier must be unlimited")
