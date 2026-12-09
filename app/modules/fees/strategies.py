from abc import ABC, abstractmethod
from decimal import ROUND_CEILING, Decimal


class FeeStrategy(ABC):
    @abstractmethod
    def calculate(self, bill_amount: Decimal) -> Decimal:
        pass


class FixedFeeStrategy(FeeStrategy):
    def __init__(self, fixed_fee: Decimal):
        self.fixed_fee = fixed_fee

    def calculate(self, bill_amount: Decimal) -> Decimal:
        return self.fixed_fee


class PercentageFeeStrategy(FeeStrategy):
    def __init__(self, rate: Decimal, min_fee: Decimal):
        self.rate = rate
        self.min_fee = min_fee

    def calculate(self, bill_amount: Decimal) -> Decimal:
        fee = bill_amount * self.rate
        fee = max(fee, self.min_fee)

        return fee.quantize(
            Decimal("0.01"),
            rounding=ROUND_CEILING,
        )


class TieredFeeStrategy(FeeStrategy):
    def __init__(
        self,
        threshold: Decimal,
        lower_fee: Decimal,
        upper_fee: Decimal,
    ):
        self.tiers = [
            (Decimal("0.00"), threshold, lower_fee),
            (threshold + Decimal("0.01"), None, upper_fee),
        ]

    @classmethod
    def from_tiers(cls, tiers):
        strategy = cls(
            Decimal("0.00"),
            Decimal("0.00"),
            Decimal("0.00"),
        )
        strategy.tiers = tiers

        return strategy

    def calculate(self, bill_amount: Decimal) -> Decimal:
        for min_amount, max_amount, fee_amount in self.tiers:
            if bill_amount >= min_amount and (
                max_amount is None
                or bill_amount <= max_amount
            ):
                return fee_amount

        raise ValueError("No matching fee tier")