from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.shared.config import SystemConfig
from app.shared.config_router import get_config_service, router
from app.shared.config_service import ConfigService

BASE_URL = "/api/v1/config"


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    SystemConfig.__table__.create(engine)

    with Session(engine) as db:
        ConfigService(db).initialize_config(
            idempotency_retention_hours=24,
        )

    app = FastAPI()
    app.include_router(router)

    def override_config_service():
        with Session(engine) as db:
            yield ConfigService(db)

    app.dependency_overrides[get_config_service] = (
        override_config_service
    )

    with TestClient(app) as test_client:
        yield test_client

    engine.dispose()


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