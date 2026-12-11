from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.modules.biller_catalog.models import Biller, FeeTier
from app.modules.fees.fee_tier_service import FeeTierService
from app.modules.fees.router import get_fee_tier_service, router

BASE_URL = "/api/v1/fees"


@pytest.fixture
def setup():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Biller.__table__.create(engine)
    FeeTier.__table__.create(engine)

    biller_id = str(uuid4())

    with Session(engine) as db:
        biller = Biller(
            id=biller_id,
            code="INTERNET_CO",
            name="InternetCo",
            protocol="REST",
            fee_type="tiered",
            commission_rate=Decimal("0.40"),
            is_active=True,
        )

        db.add(biller)
        db.commit()

    app = FastAPI()
    app.include_router(router)

    def override_fee_tier_service():
        with Session(engine) as db:
            yield FeeTierService(db)

    app.dependency_overrides[get_fee_tier_service] = (
        override_fee_tier_service
    )

    with TestClient(app) as client:
        yield client, biller_id

    engine.dispose()


@pytest.fixture
def tiers_data():
    return {
        "tiers": [
            {
                "min_amount": "0.00",
                "max_amount": "200.00",
                "fee_amount": "2.00",
            },
            {
                "min_amount": "200.01",
                "max_amount": None,
                "fee_amount": "4.00",
            },
        ]
    }


def test_list_empty_tiers(setup):
    client, biller_id = setup

    response = client.get(
        f"{BASE_URL}/billers/{biller_id}/tiers"
    )

    assert response.status_code == 200
    assert response.json() == []


def test_replace_tiers(setup, tiers_data):
    client, biller_id = setup

    response = client.put(
        f"{BASE_URL}/billers/{biller_id}/tiers",
        json=tiers_data,
    )

    assert response.status_code == 200
    assert len(response.json()) == 2

    response = client.get(
        f"{BASE_URL}/billers/{biller_id}/tiers"
    )

    assert response.status_code == 200
    assert len(response.json()) == 2
    assert Decimal(response.json()[0]["fee_amount"]) == Decimal("2.00")


def test_update_existing_tiers(setup, tiers_data):
    client, biller_id = setup

    url = f"{BASE_URL}/billers/{biller_id}/tiers"

    response = client.put(url, json=tiers_data)

    assert response.status_code == 200

    tiers_data["tiers"][0]["fee_amount"] = "3.00"

    response = client.put(url, json=tiers_data)

    assert response.status_code == 200

    response = client.get(url)

    assert len(response.json()) == 2
    assert Decimal(response.json()[0]["fee_amount"]) == Decimal("3.00")


def test_invalid_tier_gap(setup, tiers_data):
    client, biller_id = setup

    url = f"{BASE_URL}/billers/{biller_id}/tiers"

    response = client.put(url, json=tiers_data)

    assert response.status_code == 200

    tiers_data["tiers"][1]["min_amount"] = "250.00"

    response = client.put(url, json=tiers_data)

    assert response.status_code == 400

    response = client.get(url)

    assert len(response.json()) == 2
    assert Decimal(response.json()[1]["min_amount"]) == Decimal("200.01")


def test_negative_fee(setup, tiers_data):
    client, biller_id = setup

    tiers_data["tiers"][0]["fee_amount"] = "-2.00"

    response = client.put(
        f"{BASE_URL}/billers/{biller_id}/tiers",
        json=tiers_data,
    )

    assert response.status_code == 422


def test_empty_tiers(setup):
    client, biller_id = setup

    response = client.put(
        f"{BASE_URL}/billers/{biller_id}/tiers",
        json={"tiers": []},
    )

    assert response.status_code == 422


def test_biller_not_found(setup, tiers_data):
    client, _ = setup

    response = client.put(
        f"{BASE_URL}/billers/{uuid4()}/tiers",
        json=tiers_data,
    )

    assert response.status_code == 400