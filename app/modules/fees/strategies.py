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
            Decimal("0.01"), rounding=ROUND_CEILING
        )


class TieredFeeStrategy(FeeStrategy):
    def __init__(
        self,
        threshold: Decimal,
        lower_fee: Decimal,
        upper_fee: Decimal,
    ):
        self.threshold = threshold
        self.lower_fee = lower_fee
        self.upper_fee = upper_fee

    def calculate(self, bill_amount: Decimal) -> Decimal:
        if bill_amount <= self.threshold:
            return self.lower_fee

        return self.upper_fee