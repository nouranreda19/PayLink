from decimal import Decimal

from app.modules.fees.strategies import (
    FixedFeeStrategy,
    PercentageFeeStrategy,
    TieredFeeStrategy,
)


def test_electricity_fixed_fee():
    strategy = FixedFeeStrategy(Decimal("2.50"))
    fee = strategy.calculate(Decimal("350.00"))
    assert fee == Decimal("2.50")


def test_water_fixed_fee():
    strategy = FixedFeeStrategy(Decimal("2.50"))
    fee = strategy.calculate(Decimal("100.00"))
    assert fee == Decimal("2.50")


def test_mobile_percentage_fee():
    strategy = PercentageFeeStrategy(
        Decimal("0.015"), Decimal("1.00")
    )
    fee = strategy.calculate(Decimal("200.00"))
    assert fee == Decimal("3.00")


def test_mobile_minimum_fee():
    strategy = PercentageFeeStrategy(
        Decimal("0.015"), Decimal("1.00")
    )
    fee = strategy.calculate(Decimal("20.00"))
    assert fee == Decimal("1.00")


def test_mobile_fee_rounding():
    strategy = PercentageFeeStrategy(
        Decimal("0.015"), Decimal("1.00")
    )
    fee = strategy.calculate(Decimal("100.10"))
    assert fee == Decimal("1.51")


def test_internet_lower_tier():
    strategy = TieredFeeStrategy(
        Decimal("200.00"), Decimal("2.00"), Decimal("4.00")
    )
    fee = strategy.calculate(Decimal("200.00"))
    assert fee == Decimal("2.00")


def test_internet_upper_tier():
    strategy = TieredFeeStrategy(
        Decimal("200.00"), Decimal("2.00"), Decimal("4.00")
    )
    fee = strategy.calculate(Decimal("200.01"))
    assert fee == Decimal("4.00")