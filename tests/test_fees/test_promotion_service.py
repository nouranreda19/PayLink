from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.modules.biller_catalog.models import Biller, Promotion
from app.modules.fees.promotion_service import PromotionService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")

    Biller.__table__.create(engine)
    Promotion.__table__.create(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


@pytest.fixture
def biller(db):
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
    db.commit()
    db.refresh(biller)

    return biller


@pytest.fixture
def service(db):
    return PromotionService(db)


def test_create_promotion(service, biller):
    promotion = service.create_promotion(
        UUID(biller.id),
        "December Offer",
        date(2026, 12, 1),
        date(2026, 12, 31),
    )

    assert promotion.name == "December Offer"
    assert promotion.biller_id == biller.id
    assert promotion.is_active is True


def test_invalid_promotion_dates(service, biller):
    with pytest.raises(ValueError, match="Invalid promotion dates"):
        service.create_promotion(
            UUID(biller.id),
            "Invalid Offer",
            date(2026, 12, 31),
            date(2026, 12, 1),
        )


def test_list_promotions(service, biller):
    service.create_promotion(
        UUID(biller.id),
        "December Offer",
        date(2026, 12, 1),
        date(2026, 12, 31),
    )

    promotions = service.list_promotions(UUID(biller.id))

    assert len(promotions) == 1
    assert promotions[0].name == "December Offer"


def test_disable_promotion(service, biller):
    promotion = service.create_promotion(
        UUID(biller.id),
        "December Offer",
        date(2026, 12, 1),
        date(2026, 12, 31),
    )

    disabled = service.disable_promotion(UUID(promotion.id))

    assert disabled.is_active is False


def test_promotion_for_disabled_biller(service, biller, db):
    biller.is_active = False
    db.commit()

    with pytest.raises(ValueError, match="Biller is not available"):
        service.create_promotion(
            UUID(biller.id),
            "December Offer",
            date(2026, 12, 1),
            date(2026, 12, 31),
        )


def test_invalid_promotion_name(service, biller):
    with pytest.raises(ValueError, match="Invalid promotion name"):
        service.create_promotion(
            UUID(biller.id),
            "",
            date(2026, 12, 1),
            date(2026, 12, 31),
        )
