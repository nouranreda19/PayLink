from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.modules.biller_catalog.models import Biller, BillerService
from app.seed import seed_data
from app.shared.config import SystemConfig


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")

    Biller.__table__.create(engine)
    BillerService.__table__.create(engine)
    SystemConfig.__table__.create(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


def test_seed_creates_three_billers(db):
    seed_data(db, 24)

    assert db.query(Biller).count() == 3

    codes = {biller.code for biller in db.query(Biller).all()}

    assert codes == {
        "ELECTRO_CO",
        "AQUA_CO",
        "TOPUP_NET",
    }


def test_seed_creates_three_services(db):
    seed_data(db, 24)

    assert db.query(BillerService).count() == 3


def test_seed_creates_system_config(db):
    seed_data(db, 24)

    config = db.query(SystemConfig).one()

    assert config.min_single_payment == Decimal("5.00")
    assert config.max_single_payment == Decimal("10000.00")
    assert config.basic_daily_limit == Decimal("5000.00")
    assert config.verified_daily_limit == Decimal("30000.00")
    assert config.idempotency_retention_hours == 24


def test_seed_does_not_duplicate_data(db):
    seed_data(db, 24)
    seed_data(db, 24)

    assert db.query(Biller).count() == 3
    assert db.query(BillerService).count() == 3
    assert db.query(SystemConfig).count() == 1


def test_seed_preserves_updated_fee(db):
    seed_data(db, 24)

    biller = db.query(Biller).filter_by(code="ELECTRO_CO").one()

    biller.fixed_fee = Decimal("4.00")
    db.commit()

    seed_data(db, 24)

    db.refresh(biller)

    assert biller.fixed_fee == Decimal("4.00")


def test_seed_preserves_disabled_biller(db):
    seed_data(db, 24)

    biller = db.query(Biller).filter_by(code="ELECTRO_CO").one()

    biller.is_active = False
    db.commit()

    seed_data(db, 24)

    db.refresh(biller)

    assert biller.is_active is False


def test_seed_preserves_existing_config(db):
    seed_data(db, 24)

    config = db.query(SystemConfig).one()

    config.basic_daily_limit = Decimal("6000.00")
    db.commit()

    seed_data(db, 48)

    db.refresh(config)

    assert config.basic_daily_limit == Decimal("6000.00")
    assert config.idempotency_retention_hours == 24


def test_seed_creates_correct_fee_settings(db):
    seed_data(db, 24)

    electro = db.query(Biller).filter_by(code="ELECTRO_CO").one()

    aqua = db.query(Biller).filter_by(code="AQUA_CO").one()

    topup = db.query(Biller).filter_by(code="TOPUP_NET").one()

    assert electro.fixed_fee == Decimal("2.50")
    assert aqua.fixed_fee == Decimal("2.50")

    assert topup.percentage_rate == Decimal("0.015")
    assert topup.min_fee == Decimal("1.00")


def test_seed_creates_correct_required_fields(db):
    seed_data(db, 24)

    services = {
        service.code: service.required_fields_schema
        for service in db.query(BillerService).all()
    }

    assert services == {
        "ELECTRICITY": {"required": ["meter_number"]},
        "WATER": {"required": ["account_number"]},
        "MOBILE_TOPUP": {"required": ["phone_number"]},
    }


def test_seed_rejects_invalid_retention(db):
    with pytest.raises(
        ValueError,
        match="Retention hours must be positive",
    ):
        seed_data(db, 0)

    assert db.query(SystemConfig).count() == 0
    assert db.query(Biller).count() == 0
