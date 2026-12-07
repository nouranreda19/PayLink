from decimal import Decimal


class FixedFeeStrategy:
    def __init__(self, fixed_fee: Decimal):
        self.fixed_fee = fixed_fee

    def calculate(self, bill_amount: Decimal) -> Decimal:
        raise NotImplementedError


class PercentageFeeStrategy:
    def __init__(self, rate: Decimal, min_fee: Decimal):
        self.rate = rate
        self.min_fee = min_fee

    def calculate(self, bill_amount: Decimal) -> Decimal:
        raise NotImplementedError


class TieredFeeStrategy:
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
        raise NotImplementedError