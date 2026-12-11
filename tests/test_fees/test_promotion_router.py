
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.modules.biller_catalog.models import Biller, Promotion
from app.modules.fees.promotion_service import PromotionService
from app.modules.fees.router import get_promotion_service, router

BASE_URL = "/api/v1/fees"


@pytest.fixture
def setup():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Biller.__table__.create(engine)
    Promotion.__table__.create(engine)

    biller_id = str(uuid4())

    with Session(engine) as db:
        biller = Biller(
            id=biller_id,
            code="ELECTRO_CO",
            name="ElectroCo",
            protocol="REST",
            fee_type="fixed",
            fixed_fee=Decimal("2.50"),
            commission_rate=Decimal("0.40"),
            is_active=True,
        )

        db.add(biller)
        db.commit()

    app = FastAPI()
    app.include_router(router)

    def override_promotion_service():
        with Session(engine) as db:
            yield PromotionService(db)

    app.dependency_overrides[get_promotion_service] = (
        override_promotion_service
    )

    with TestClient(app) as client:
        yield client, biller_id

    engine.dispose()


@pytest.fixture
def promotion_data():
    return {
        "name": "December Promotion",
        "start_date": "2026-12-01",
        "end_date": "2026-12-31",
    }


def test_create_promotion(setup, promotion_data):
    client, biller_id = setup

    response = client.post(
        f"{BASE_URL}/billers/{biller_id}/promotions",
        json=promotion_data,
    )

    assert response.status_code == 201
    assert response.json()["name"] == "December Promotion"
    assert response.json()["biller_id"] == biller_id
    assert response.json()["is_active"] is True


def test_list_promotions(setup, promotion_data):
    client, biller_id = setup

    url = f"{BASE_URL}/billers/{biller_id}/promotions"

    response = client.post(url, json=promotion_data)

    assert response.status_code == 201

    response = client.get(url)

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["name"] == "December Promotion"


def test_list_empty_promotions(setup):
    client, biller_id = setup

    response = client.get(
        f"{BASE_URL}/billers/{biller_id}/promotions"
    )

    assert response.status_code == 200
    assert response.json() == []


def test_disable_promotion(setup, promotion_data):
    client, biller_id = setup

    response = client.post(
        f"{BASE_URL}/billers/{biller_id}/promotions",
        json=promotion_data,
    )

    assert response.status_code == 201

    promotion_id = response.json()["id"]

    response = client.patch(
        f"{BASE_URL}/promotions/{promotion_id}/disable"
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is False

    response = client.get(
        f"{BASE_URL}/billers/{biller_id}/promotions"
    )

    assert response.status_code == 200
    assert response.json()[0]["is_active"] is False


def test_invalid_promotion_dates(setup, promotion_data):
    client, biller_id = setup

    promotion_data["start_date"] = "2027-01-01"

    response = client.post(
        f"{BASE_URL}/billers/{biller_id}/promotions",
        json=promotion_data,
    )

    assert response.status_code == 400


def test_empty_promotion_name(setup, promotion_data):
    client, biller_id = setup

    promotion_data["name"] = ""

    response = client.post(
        f"{BASE_URL}/billers/{biller_id}/promotions",
        json=promotion_data,
    )

    assert response.status_code == 422


def test_biller_not_found(setup, promotion_data):
    client, _ = setup

    response = client.post(
        f"{BASE_URL}/billers/{uuid4()}/promotions",
        json=promotion_data,
    )

    assert response.status_code == 400


def test_promotion_not_found(setup):
    client, _ = setup

    response = client.patch(
        f"{BASE_URL}/promotions/{uuid4()}/disable"
    )

    assert response.status_code == 404