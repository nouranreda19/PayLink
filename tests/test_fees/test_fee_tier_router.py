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
from app.modules.biller_catalog.models import Biller, FeeTier
from app.modules.fees.fee_tier_service import FeeTierService
from app.modules.fees.router import get_fee_tier_service, router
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
    FeeTier.__table__.create(test_engine)
    AuditLog.__table__.create(test_engine)

    yield test_engine

    test_engine.dispose()


@pytest.fixture
def setup(engine):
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
            yield FeeTierService(
                db=db,
                audit_service=AuditAdapter(db, SystemClock()),
            )

    def override_current_user():
        return User(
            id=ADMIN_ID,
            role="ADMIN",
            status="ACTIVE",
        )

    app.dependency_overrides[get_fee_tier_service] = (
        override_fee_tier_service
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


# ==================== Fee Tier Tests ====================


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


# ==================== Audit Tests ====================


def test_replace_tiers_creates_audit(setup, engine, tiers_data):
    client, biller_id = setup

    response = client.put(
        f"{BASE_URL}/billers/{biller_id}/tiers",
        json=tiers_data,
    )

    assert response.status_code == 200

    with Session(engine) as db:
        log = db.query(AuditLog).one()

        assert str(log.actor_id) == ADMIN_ID
        assert log.actor_role == "ADMIN"
        assert log.action == "REPLACE_FEE_TIERS"
        assert log.entity_type == "BILLER"
        assert str(log.entity_id) == biller_id

        assert log.metadata_json["before"] == []

        after = log.metadata_json["after"]

        assert len(after) == 2
        assert Decimal(after[0]["fee_amount"]) == Decimal("2.00")
        assert Decimal(after[1]["fee_amount"]) == Decimal("4.00")
        assert after[1]["max_amount"] is None


def test_update_tiers_records_before_and_after(
    setup,
    engine,
    tiers_data,
):
    client, biller_id = setup

    url = f"{BASE_URL}/billers/{biller_id}/tiers"

    assert client.put(url, json=tiers_data).status_code == 200

    tiers_data["tiers"][0]["fee_amount"] = "3.00"

    assert client.put(url, json=tiers_data).status_code == 200

    with Session(engine) as db:
        logs = db.query(AuditLog).all()

        assert len(logs) == 2

        log = next(
            item
            for item in logs
            if item.metadata_json["before"]
        )

        before = log.metadata_json["before"]
        after = log.metadata_json["after"]

        assert Decimal(before[0]["fee_amount"]) == Decimal("2.00")
        assert Decimal(after[0]["fee_amount"]) == Decimal("3.00")


def test_invalid_tiers_do_not_create_audit(
    setup,
    engine,
    tiers_data,
):
    client, biller_id = setup

    url = f"{BASE_URL}/billers/{biller_id}/tiers"

    assert client.put(url, json=tiers_data).status_code == 200

    tiers_data["tiers"][1]["min_amount"] = "250.00"

    response = client.put(url, json=tiers_data)

    assert response.status_code == 400

    with Session(engine) as db:
        assert db.query(AuditLog).count() == 1


def test_audit_failure_rolls_back_tier_replacement(
    setup,
    engine,
    tiers_data,
):
    client, biller_id = setup

    url = f"{BASE_URL}/billers/{biller_id}/tiers"

    assert client.put(url, json=tiers_data).status_code == 200

    original_record = AuditAdapter.record

    def failing_record(self, *args, **kwargs):
        original_record(self, *args, **kwargs)
        raise RuntimeError("Audit recording failed")

    tiers_data["tiers"][0]["fee_amount"] = "3.00"

    with patch.object(
        AuditAdapter,
        "record",
        failing_record,
    ):
        response = client.put(url, json=tiers_data)

    assert response.status_code == 500

    with Session(engine) as db:
        tiers = (
            db.query(FeeTier)
            .filter(FeeTier.biller_id == biller_id)
            .order_by(FeeTier.min_amount)
            .all()
        )

        assert len(tiers) == 2
        assert tiers[0].fee_amount == Decimal("2.00")
        assert tiers[1].fee_amount == Decimal("4.00")
        assert db.query(AuditLog).count() == 1