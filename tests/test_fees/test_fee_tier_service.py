from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.modules.biller_catalog.models import Biller, FeeTier
from app.modules.fees.fee_tier_service import FeeTierService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")

    Biller.__table__.create(engine)
    FeeTier.__table__.create(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


@pytest.fixture
def biller(db):
    biller = Biller(
        code="TEST_TIERED",
        name="Test Tiered Biller",
        protocol="REST",
        is_active=True,
        fee_type="tiered",
        commission_rate=Decimal("0.40"),
    )

    db.add(biller)
    db.commit()
    db.refresh(biller)

    return biller


@pytest.fixture
def service(db):
    return FeeTierService(db)


@pytest.fixture
def valid_tiers():
    return [
        (
            Decimal("0.00"),
            Decimal("200.00"),
            Decimal("2.00"),
        ),
        (
            Decimal("200.01"),
            None,
            Decimal("4.00"),
        ),
    ]


def test_replace_tiers(service, biller, valid_tiers):
    tiers = service.replace_tiers(
        UUID(biller.id),
        valid_tiers,
    )

    assert len(tiers) == 2
    assert tiers[0].fee_amount == Decimal("2.00")
    assert tiers[1].fee_amount == Decimal("4.00")


def test_list_tiers(service, biller, valid_tiers):
    service.replace_tiers(UUID(biller.id), valid_tiers)

    tiers = service.list_tiers(UUID(biller.id))

    assert len(tiers) == 2
    assert tiers[0].min_amount == Decimal("0.00")
    assert tiers[1].min_amount == Decimal("200.01")


def test_replace_existing_tiers(service, biller, valid_tiers):
    service.replace_tiers(UUID(biller.id), valid_tiers)

    new_tiers = [
        (Decimal("0.00"), None, Decimal("3.00")),
    ]

    service.replace_tiers(UUID(biller.id), new_tiers)

    tiers = service.list_tiers(UUID(biller.id))

    assert len(tiers) == 1
    assert tiers[0].fee_amount == Decimal("3.00")


def test_empty_tiers(service, biller):
    with pytest.raises(ValueError):
        service.replace_tiers(UUID(biller.id), [])


def test_overlapping_tiers(service, biller):
    tiers = [
        (Decimal("0.00"), Decimal("200.00"), Decimal("2.00")),
        (Decimal("150.00"), None, Decimal("4.00")),
    ]

    with pytest.raises(ValueError):
        service.replace_tiers(UUID(biller.id), tiers)


def test_gap_between_tiers(service, biller):
    tiers = [
        (Decimal("0.00"), Decimal("200.00"), Decimal("2.00")),
        (Decimal("250.00"), None, Decimal("4.00")),
    ]

    with pytest.raises(ValueError):
        service.replace_tiers(UUID(biller.id), tiers)


def test_negative_fee(service, biller):
    tiers = [
        (Decimal("0.00"), None, Decimal("-2.00")),
    ]

    with pytest.raises(ValueError):
        service.replace_tiers(UUID(biller.id), tiers)


def test_invalid_tier_range(service, biller):
    tiers = [
        (Decimal("0.00"), Decimal("-100.00"), Decimal("2.00")),
    ]

    with pytest.raises(ValueError):
        service.replace_tiers(UUID(biller.id), tiers)


def test_last_tier_must_be_unlimited(service, biller):
    tiers = [
        (Decimal("0.00"), Decimal("200.00"), Decimal("2.00")),
    ]

    with pytest.raises(ValueError):
        service.replace_tiers(UUID(biller.id), tiers)


def test_invalid_update_preserves_old_tiers(service, biller, valid_tiers):
    service.replace_tiers(UUID(biller.id), valid_tiers)

    invalid_tiers = [
        (Decimal("0.00"), None, Decimal("-5.00")),
    ]

    with pytest.raises(ValueError):
        service.replace_tiers(UUID(biller.id), invalid_tiers)

    tiers = service.list_tiers(UUID(biller.id))

    assert len(tiers) == 2
    assert tiers[0].fee_amount == Decimal("2.00")
    assert tiers[1].fee_amount == Decimal("4.00")
