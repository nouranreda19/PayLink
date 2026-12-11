from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.modules.accounts_wallet.models import User
from app.modules.audit.models import AuditLog
from app.modules.audit.repo.audit_adapter import AuditAdapter
from app.shared.clock import SystemClock
from app.shared.config import SystemConfig
from app.shared.config_router import get_config_service, router
from app.shared.config_service import ConfigService
from app.shared.security.dependencies import get_current_user

BASE_URL = "/api/v1/config"
ADMIN_ID = str(uuid4())


@pytest.fixture
def engine():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    SystemConfig.__table__.create(test_engine)
    AuditLog.__table__.create(test_engine)

    with Session(test_engine) as db:
        ConfigService(db).initialize_config(
            idempotency_retention_hours=24,
        )

    yield test_engine

    test_engine.dispose()


@pytest.fixture
def client(engine):
    app = FastAPI()
    app.include_router(router)

    def override_config_service():
        with Session(engine) as db:
            yield ConfigService(
                db=db,
                audit_service=AuditAdapter(db, SystemClock()),
            )

    def override_current_user():
        return User(
            id=ADMIN_ID,
            role="ADMIN",
            status="ACTIVE",
        )

    app.dependency_overrides[get_config_service] = (
        override_config_service
    )

    app.dependency_overrides[get_current_user] = (
        override_current_user
    )

    with TestClient(
        app,
        raise_server_exceptions=False,
    ) as test_client:
        yield test_client


@pytest.fixture
def limits_data():
    return {
        "min_single_payment": "10.00",
        "max_single_payment": "15000.00",
        "basic_daily_limit": "6000.00",
        "verified_daily_limit": "35000.00",
    }


@pytest.fixture
def velocity_data():
    return {
        "max_payments": 8,
        "window_seconds": 120,
        "block_minutes": 15,
    }


def test_get_config(client):
    response = client.get(BASE_URL)

    assert response.status_code == 200
    assert Decimal(response.json()["min_single_payment"]) == Decimal("5.00")
    assert response.json()["velocity_max_payments"] == 5


def test_update_limits(client, limits_data):
    response = client.patch(
        f"{BASE_URL}/limits",
        json=limits_data,
    )

    assert response.status_code == 200

    response = client.get(BASE_URL)

    assert response.status_code == 200
    assert Decimal(response.json()["min_single_payment"]) == Decimal("10.00")
    assert Decimal(response.json()["max_single_payment"]) == Decimal("15000.00")


def test_invalid_limits(client, limits_data):
    limits_data["min_single_payment"] = "20000.00"

    response = client.patch(
        f"{BASE_URL}/limits",
        json=limits_data,
    )

    assert response.status_code == 400

    response = client.get(BASE_URL)

    assert Decimal(response.json()["min_single_payment"]) == Decimal("5.00")


def test_negative_limits(client, limits_data):
    limits_data["min_single_payment"] = "-5.00"

    response = client.patch(
        f"{BASE_URL}/limits",
        json=limits_data,
    )

    assert response.status_code == 422


def test_update_velocity(client, velocity_data):
    response = client.patch(
        f"{BASE_URL}/velocity",
        json=velocity_data,
    )

    assert response.status_code == 200

    response = client.get(BASE_URL)

    assert response.status_code == 200
    assert response.json()["velocity_max_payments"] == 8
    assert response.json()["velocity_window_seconds"] == 120
    assert response.json()["velocity_block_minutes"] == 15


def test_invalid_velocity(client, velocity_data):
    velocity_data["max_payments"] = 0

    response = client.patch(
        f"{BASE_URL}/velocity",
        json=velocity_data,
    )

    assert response.status_code == 422

    response = client.get(BASE_URL)

    assert response.json()["velocity_max_payments"] == 5


# Audit tests


def test_update_limits_creates_audit_log(
    client,
    engine,
    limits_data,
):
    response = client.patch(
        f"{BASE_URL}/limits",
        json=limits_data,
    )

    assert response.status_code == 200

    with Session(engine) as db:
        log = db.query(AuditLog).one()
        config = db.query(SystemConfig).one()

        assert str(log.actor_id) == ADMIN_ID
        assert log.actor_role == "ADMIN"
        assert log.action == "UPDATE_PAYMENT_LIMITS"
        assert log.entity_type == "SYSTEM_CONFIG"
        assert str(log.entity_id) == str(config.id)

        before = log.metadata_json["before"]
        after = log.metadata_json["after"]

        assert Decimal(before["min_single_payment"]) == Decimal("5.00")
        assert Decimal(after["min_single_payment"]) == Decimal("10.00")

        assert Decimal(before["max_single_payment"]) == Decimal("10000.00")
        assert Decimal(after["max_single_payment"]) == Decimal("15000.00")


def test_update_velocity_creates_audit_log(
    client,
    engine,
    velocity_data,
):
    response = client.patch(
        f"{BASE_URL}/velocity",
        json=velocity_data,
    )

    assert response.status_code == 200

    with Session(engine) as db:
        log = db.query(AuditLog).one()

        assert str(log.actor_id) == ADMIN_ID
        assert log.actor_role == "ADMIN"
        assert log.action == "UPDATE_VELOCITY_SETTINGS"

        before = log.metadata_json["before"]
        after = log.metadata_json["after"]

        assert before["velocity_max_payments"] == 5
        assert after["velocity_max_payments"] == 8

        assert before["velocity_window_seconds"] == 60
        assert after["velocity_window_seconds"] == 120

        assert before["velocity_block_minutes"] == 10
        assert after["velocity_block_minutes"] == 15


def test_invalid_limits_do_not_create_audit_log(
    client,
    engine,
    limits_data,
):
    limits_data["min_single_payment"] = "20000.00"

    response = client.patch(
        f"{BASE_URL}/limits",
        json=limits_data,
    )

    assert response.status_code == 400

    with Session(engine) as db:
        assert db.query(AuditLog).count() == 0


def test_invalid_velocity_does_not_create_audit_log(
    client,
    engine,
    velocity_data,
):
    velocity_data["max_payments"] = 0

    response = client.patch(
        f"{BASE_URL}/velocity",
        json=velocity_data,
    )

    assert response.status_code == 422

    with Session(engine) as db:
        assert db.query(AuditLog).count() == 0


def test_audit_failure_rolls_back_config_update(
    client,
    engine,
    limits_data,
):
    original_record = AuditAdapter.record

    def failing_record(self, *args, **kwargs):
        original_record(self, *args, **kwargs)
        raise RuntimeError("Audit recording failed")

    with patch.object(
        AuditAdapter,
        "record",
        failing_record,
    ):
        response = client.patch(
            f"{BASE_URL}/limits",
            json=limits_data,
        )

    assert response.status_code == 500

    with Session(engine) as db:
        config = db.query(SystemConfig).one()

        assert config.min_single_payment == Decimal("5.00")
        assert config.max_single_payment == Decimal("10000.00")
        assert config.basic_daily_limit == Decimal("5000.00")
        assert config.verified_daily_limit == Decimal("30000.00")
        assert db.query(AuditLog).count() == 0