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
from app.modules.biller_catalog.models import Biller, Promotion
from app.modules.fees.promotion_service import PromotionService
from app.modules.fees.router import get_promotion_service, router
from app.shared.clock import SystemClock
from app.shared.security.dependencies import get_current_user

BASE_URL = "/api/v1/fees"
ADMIN_ID = str(uuid4())


@pytest.fixture
def engine():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Biller.__table__.create(test_engine)
    Promotion.__table__.create(test_engine)
    AuditLog.__table__.create(test_engine)

    yield test_engine

    test_engine.dispose()


@pytest.fixture
def setup(engine):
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
            yield PromotionService(
                db=db,
                audit_service=AuditAdapter(db, SystemClock()),
            )

    def override_current_user():
        return User(
            id=ADMIN_ID,
            role="ADMIN",
            status="ACTIVE",
        )

    app.dependency_overrides[get_promotion_service] = (
        override_promotion_service
    )

    app.dependency_overrides[get_current_user] = (
        override_current_user
    )

    with TestClient(
        app,
        raise_server_exceptions=False,
    ) as client:
        yield client, biller_id


@pytest.fixture
def promotion_data():
    return {
        "name": "December Promotion",
        "start_date": "2026-12-01",
        "end_date": "2026-12-31",
    }


# ==================== Promotion Tests ====================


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


# ==================== Audit Tests ====================


def test_create_promotion_audit(
    setup,
    engine,
    promotion_data,
):
    client, biller_id = setup

    response = client.post(
        f"{BASE_URL}/billers/{biller_id}/promotions",
        json=promotion_data,
    )

    assert response.status_code == 201

    promotion_id = response.json()["id"]

    with Session(engine) as db:
        log = db.query(AuditLog).one()

        assert str(log.actor_id) == ADMIN_ID
        assert log.actor_role == "ADMIN"
        assert log.action == "CREATE_PROMOTION"
        assert log.entity_type == "PROMOTION"
        assert str(log.entity_id) == promotion_id

        assert log.metadata_json["before"] is None

        after = log.metadata_json["after"]

        assert after["name"] == "December Promotion"
        assert after["start_date"] == "2026-12-01"
        assert after["end_date"] == "2026-12-31"
        assert after["is_active"] is True


def test_disable_promotion_audit(
    setup,
    engine,
    promotion_data,
):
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

    with Session(engine) as db:
        log = (
            db.query(AuditLog)
            .filter(AuditLog.action == "DISABLE_PROMOTION")
            .one()
        )

        assert str(log.actor_id) == ADMIN_ID
        assert log.actor_role == "ADMIN"
        assert log.entity_type == "PROMOTION"
        assert str(log.entity_id) == promotion_id

        assert log.metadata_json["before"]["is_active"] is True
        assert log.metadata_json["after"]["is_active"] is False


def test_invalid_promotion_does_not_create_audit(
    setup,
    engine,
    promotion_data,
):
    client, biller_id = setup

    promotion_data["start_date"] = "2027-01-01"

    response = client.post(
        f"{BASE_URL}/billers/{biller_id}/promotions",
        json=promotion_data,
    )

    assert response.status_code == 400

    with Session(engine) as db:
        assert db.query(Promotion).count() == 0
        assert db.query(AuditLog).count() == 0


def test_audit_failure_rolls_back_promotion_creation(
    setup,
    engine,
    promotion_data,
):
    client, biller_id = setup

    original_record = AuditAdapter.record

    def failing_record(self, *args, **kwargs):
        original_record(self, *args, **kwargs)
        raise RuntimeError("Audit recording failed")

    with patch.object(
        AuditAdapter,
        "record",
        failing_record,
    ):
        response = client.post(
            f"{BASE_URL}/billers/{biller_id}/promotions",
            json=promotion_data,
        )

    assert response.status_code == 500

    with Session(engine) as db:
        assert db.query(Promotion).count() == 0
        assert db.query(AuditLog).count() == 0


def test_audit_failure_rolls_back_promotion_disable(
    setup,
    engine,
    promotion_data,
):
    client, biller_id = setup

    response = client.post(
        f"{BASE_URL}/billers/{biller_id}/promotions",
        json=promotion_data,
    )

    assert response.status_code == 201

    promotion_id = response.json()["id"]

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
            f"{BASE_URL}/promotions/{promotion_id}/disable"
        )

    assert response.status_code == 500

    with Session(engine) as db:
        promotion = db.get(Promotion, promotion_id)

        assert promotion.is_active is True
        assert db.query(AuditLog).count() == 1