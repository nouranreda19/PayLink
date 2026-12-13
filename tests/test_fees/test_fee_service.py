from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.modules.biller_catalog.models import (
    Biller,
    BillerService,
    FeeTier,
    Promotion,
)
from app.modules.fees.service import FeeService


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setenv("AGENT_COMMISSION_RATE", "0.40")
    engine = create_engine("sqlite:///:memory:")

    Biller.__table__.create(engine)
    BillerService.__table__.create(engine)
    FeeTier.__table__.create(engine)
    Promotion.__table__.create(engine)

    with Session(engine) as db:
        biller = Biller(
            code="ELECTRO_CO",
            name="ElectroCo",
            protocol="REST",
            is_active=True,
            fee_type="fixed",
            fixed_fee=Decimal("2.50"),
            commission_rate=Decimal("0.40"),
        )

        db.add(biller)
        db.flush()

        service = BillerService(
            biller_id=biller.id,
            code="ELECTRICITY",
            name="Electricity",
            required_fields_schema={},
            is_active=True,
        )

        db.add(service)
        db.commit()

        yield db, FeeService(db), biller, service

    engine.dispose()


def test_fixed_fee(setup):
    _, fee_service, biller, service = setup

    fee = fee_service.calculate_fee(
        UUID(biller.id),
        UUID(service.id),
        Decimal("350.00"),
    )

    assert fee == Decimal("2.50")


def test_percentage_fee(setup):
    db, fee_service, biller, service = setup

    biller.fee_type = "percentage"
    biller.percentage_rate = Decimal("0.015")
    biller.min_fee = Decimal("1.00")
    db.commit()

    fee = fee_service.calculate_fee(
        UUID(biller.id),
        UUID(service.id),
        Decimal("200.00"),
    )

    assert fee == Decimal("3.00")


def test_tiered_fee(setup):
    db, fee_service, biller, service = setup

    biller.fee_type = "tiered"

    db.add_all([
        FeeTier(
            biller_id=biller.id,
            min_amount=Decimal("0.00"),
            max_amount=Decimal("200.00"),
            fee_amount=Decimal("2.00"),
        ),
        FeeTier(
            biller_id=biller.id,
            min_amount=Decimal("200.01"),
            max_amount=None,
            fee_amount=Decimal("4.00"),
        ),
    ])

    db.commit()

    assert fee_service.calculate_fee(
        UUID(biller.id),
        UUID(service.id),
        Decimal("200.00"),
    ) == Decimal("2.00")

    assert fee_service.calculate_fee(
        UUID(biller.id),
        UUID(service.id),
        Decimal("200.01"),
    ) == Decimal("4.00")


def test_active_promotion(setup):
    db, fee_service, biller, service = setup

    today = datetime.now(ZoneInfo("Africa/Cairo")).date()

    promotion = Promotion(
        biller_id=biller.id,
        name="Free Fees",
        start_date=today,
        end_date=today,
        is_active=True,
    )

    db.add(promotion)
    db.commit()

    fee = fee_service.calculate_fee(
        UUID(biller.id),
        UUID(service.id),
        Decimal("350.00"),
    )

    assert fee == Decimal("0.00")


def test_expired_promotion(setup):
    db, fee_service, biller, service = setup

    today = datetime.now(ZoneInfo("Africa/Cairo")).date()

    promotion = Promotion(
        biller_id=biller.id,
        name="Expired Offer",
        start_date=today - timedelta(days=10),
        end_date=today - timedelta(days=1),
        is_active=True,
    )

    db.add(promotion)
    db.commit()

    fee = fee_service.calculate_fee(
        UUID(biller.id),
        UUID(service.id),
        Decimal("350.00"),
    )

    assert fee == Decimal("2.50")


def test_future_promotion(setup):
    db, fee_service, biller, service = setup

    today = datetime.now(ZoneInfo("Africa/Cairo")).date()

    promotion = Promotion(
        biller_id=biller.id,
        name="Future Offer",
        start_date=today + timedelta(days=1),
        end_date=today + timedelta(days=10),
        is_active=True,
    )

    db.add(promotion)
    db.commit()

    fee = fee_service.calculate_fee(
        UUID(biller.id),
        UUID(service.id),
        Decimal("350.00"),
    )

    assert fee == Decimal("2.50")


def test_disabled_promotion(setup):
    db, fee_service, biller, service = setup

    today = datetime.now(ZoneInfo("Africa/Cairo")).date()

    promotion = Promotion(
        biller_id=biller.id,
        name="Disabled Offer",
        start_date=today,
        end_date=today + timedelta(days=5),
        is_active=False,
    )

    db.add(promotion)
    db.commit()

    fee = fee_service.calculate_fee(
        UUID(biller.id),
        UUID(service.id),
        Decimal("350.00"),
    )

    assert fee == Decimal("2.50")


def test_disabled_biller(setup):
    db, fee_service, biller, service = setup

    biller.is_active = False
    db.commit()

    with pytest.raises(ValueError):
        fee_service.calculate_fee(
            UUID(biller.id),
            UUID(service.id),
            Decimal("350.00"),
        )


def test_agent_commission(setup):
    _, fee_service, _, _ = setup

    commission = fee_service.calculate_commission(
        Decimal("2.50"), True
    )

    assert commission == Decimal("1.00")


def test_customer_commission(setup):
    _, fee_service, _, _ = setup

    commission = fee_service.calculate_commission(
        Decimal("2.50"), False
    )

    assert commission == Decimal("0.00")


def test_promotion_commission(setup):
    _, fee_service, _, _ = setup

    commission = fee_service.calculate_commission(
        Decimal("0.00"), True
    )

    assert commission == Decimal("0.00")

def test_commission_uses_configured_rate(setup, monkeypatch):
    _, fee_service, _, _ = setup

    monkeypatch.setenv("AGENT_COMMISSION_RATE", "0.30")

    commission = fee_service.calculate_commission(
        Decimal("10.00"), True
    )

    assert commission == Decimal("3.00")


def test_commission_rounding(setup):
    _, fee_service, _, _ = setup

    commission = fee_service.calculate_commission(
        Decimal("2.51"), True
    )

    assert commission == Decimal("1.01")


def test_customer_commission_with_custom_rate(setup, monkeypatch):
    _, fee_service, _, _ = setup

    monkeypatch.setenv("AGENT_COMMISSION_RATE", "0.50")

    commission = fee_service.calculate_commission(
        Decimal("10.00"), False
    )

    assert commission == Decimal("0.00")


def test_commission_with_large_fee(setup):
    _, fee_service, _, _ = setup

    commission = fee_service.calculate_commission(
        Decimal("250.00"), True
    )

    assert commission == Decimal("100.00")