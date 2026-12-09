from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.shared.config import SystemConfig
from app.shared.config_service import ConfigService


@pytest.fixture
def service():
    engine = create_engine("sqlite:///:memory:")

    SystemConfig.__table__.create(engine)

    with Session(engine) as db:
        yield ConfigService(db)

    engine.dispose()


def test_initialize_config(service):
    config = service.initialize_config(24)

    assert config.min_single_payment == Decimal("5.00")
    assert config.max_single_payment == Decimal("10000.00")
    assert config.basic_daily_limit == Decimal("5000.00")
    assert config.verified_daily_limit == Decimal("30000.00")
    assert config.velocity_max_payments == 5
    assert config.velocity_window_seconds == 60
    assert config.velocity_block_minutes == 10
    assert config.live_biller_timeout_seconds == 10
    assert config.async_callback_timeout_seconds == 300
    assert config.idempotency_retention_hours == 24


def test_get_config(service):
    created = service.initialize_config(24)
    retrieved = service.get_config()

    assert retrieved.id == created.id


def test_get_config_when_missing(service):
    with pytest.raises(ValueError):
        service.get_config()


def test_initialize_does_not_duplicate(service):
    first = service.initialize_config(24)
    second = service.initialize_config(48)

    assert first.id == second.id
    assert second.idempotency_retention_hours == 24


def test_invalid_retention_hours(service):
    with pytest.raises(ValueError):
        service.initialize_config(0)


def test_update_limits(service):
    service.initialize_config(24)

    service.update_limits(
        min_single_payment=Decimal("10.00"),
        max_single_payment=Decimal("8000.00"),
        basic_daily_limit=Decimal("4000.00"),
        verified_daily_limit=Decimal("25000.00"),
    )

    config = service.get_config()

    assert config.min_single_payment == Decimal("10.00")
    assert config.max_single_payment == Decimal("8000.00")
    assert config.basic_daily_limit == Decimal("4000.00")
    assert config.verified_daily_limit == Decimal("25000.00")


def test_invalid_limits(service):
    service.initialize_config(24)

    with pytest.raises(ValueError):
        service.update_limits(
            min_single_payment=Decimal("100.00"),
            max_single_payment=Decimal("50.00"),
            basic_daily_limit=Decimal("5000.00"),
            verified_daily_limit=Decimal("30000.00"),
        )


def test_update_velocity_settings(service):
    service.initialize_config(24)

    service.update_velocity_settings(
        max_payments=8,
        window_seconds=120,
        block_minutes=15,
    )

    config = service.get_config()

    assert config.velocity_max_payments == 8
    assert config.velocity_window_seconds == 120
    assert config.velocity_block_minutes == 15


@pytest.mark.parametrize(
    "max_payments, window_seconds, block_minutes",
    [
        (0, 60, 10),
        (5, 0, 10),
        (5, 60, 0),
        (-1, 60, 10),
    ],
)
def test_invalid_velocity_settings(
    service, max_payments, window_seconds, block_minutes
):
    service.initialize_config(24)

    with pytest.raises(ValueError):
        service.update_velocity_settings(
            max_payments,
            window_seconds,
            block_minutes,
        )
