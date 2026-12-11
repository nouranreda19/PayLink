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
from app.modules.biller_catalog.models import Biller, BillerService
from app.modules.biller_catalog.router import get_catalog_service, router
from app.modules.biller_catalog.service import CatalogService
from app.shared.clock import SystemClock
from app.shared.security.dependencies import get_current_user

BASE_URL = "/api/v1/catalog"
ADMIN_ID = str(uuid4())


@pytest.fixture
def engine():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Biller.__table__.create(test_engine)
    BillerService.__table__.create(test_engine)
    AuditLog.__table__.create(test_engine)

    yield test_engine

    test_engine.dispose()


@pytest.fixture
def client(engine):
    app = FastAPI()
    app.include_router(router)

    def override_catalog_service():
        with Session(engine) as db:
            yield CatalogService(
                db=db,
                audit_service=AuditAdapter(db, SystemClock()),
            )

    def override_current_user():
        return User(
            id=ADMIN_ID,
            role="ADMIN",
            status="ACTIVE",
        )

    app.dependency_overrides[get_catalog_service] = (
        override_catalog_service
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
def biller_data():
    return {
        "code": "ELECTRO_CO",
        "name": "ElectroCo",
        "protocol": "REST",
        "fee_type": "fixed",
        "fixed_fee": "2.50",
        "commission_rate": "0.40",
    }


@pytest.fixture
def biller(client, biller_data):
    response = client.post(
        f"{BASE_URL}/billers",
        json=biller_data,
    )

    assert response.status_code == 201

    return response.json()


@pytest.fixture
def service_data():
    return {
        "code": "ELECTRICITY",
        "name": "Electricity",
        "required_fields_schema": {"required": ["meter_number"]},
    }


@pytest.fixture
def service(client, biller, service_data):
    response = client.post(
        f"{BASE_URL}/billers/{biller['id']}/services",
        json=service_data,
    )

    assert response.status_code == 201

    return response.json()


# ==================== Billers ====================


def test_create_biller(client, biller_data):
    response = client.post(
        f"{BASE_URL}/billers",
        json=biller_data,
    )

    assert response.status_code == 201
    assert response.json()["code"] == "ELECTRO_CO"
    assert response.json()["is_active"] is True


def test_list_billers(client, biller):
    response = client.get(f"{BASE_URL}/billers")

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["id"] == biller["id"]


def test_get_biller(client, biller):
    response = client.get(f"{BASE_URL}/billers/{biller['id']}")

    assert response.status_code == 200
    assert response.json()["name"] == "ElectroCo"


def test_update_biller(client, biller):
    response = client.patch(
        f"{BASE_URL}/billers/{biller['id']}",
        json={"name": "Updated ElectroCo"},
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Updated ElectroCo"


def test_disable_biller(client, biller):
    response = client.patch(
        f"{BASE_URL}/billers/{biller['id']}/disable"
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is False

    response = client.get(f"{BASE_URL}/billers")

    assert response.status_code == 200
    assert response.json() == []


def test_duplicate_biller(client, biller, biller_data):
    response = client.post(
        f"{BASE_URL}/billers",
        json=biller_data,
    )

    assert response.status_code == 400


def test_biller_not_found(client):
    response = client.get(
        f"{BASE_URL}/billers/{uuid4()}"
    )

    assert response.status_code == 404


def test_invalid_fee(client, biller_data):
    biller_data["fixed_fee"] = "-2.50"

    response = client.post(
        f"{BASE_URL}/billers",
        json=biller_data,
    )

    assert response.status_code == 422


# ==================== Services ====================


def test_create_service(client, biller, service_data):
    response = client.post(
        f"{BASE_URL}/billers/{biller['id']}/services",
        json=service_data,
    )

    assert response.status_code == 201
    assert response.json()["code"] == "ELECTRICITY"
    assert response.json()["biller_id"] == biller["id"]


def test_list_services(client, biller, service):
    response = client.get(
        f"{BASE_URL}/billers/{biller['id']}/services"
    )

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["id"] == service["id"]


def test_get_service(client, service):
    response = client.get(
        f"{BASE_URL}/services/{service['id']}"
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Electricity"


def test_update_service(client, service):
    response = client.patch(
        f"{BASE_URL}/services/{service['id']}",
        json={"name": "Updated Electricity"},
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Updated Electricity"


def test_disable_service(client, biller, service):
    response = client.patch(
        f"{BASE_URL}/services/{service['id']}/disable"
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is False

    response = client.get(
        f"{BASE_URL}/billers/{biller['id']}/services"
    )

    assert response.status_code == 200
    assert response.json() == []


def test_service_not_found(client):
    response = client.get(
        f"{BASE_URL}/services/{uuid4()}"
    )

    assert response.status_code == 404


def test_create_service_for_disabled_biller(
    client,
    biller,
    service_data,
):
    response = client.patch(
        f"{BASE_URL}/billers/{biller['id']}/disable"
    )

    assert response.status_code == 200

    response = client.post(
        f"{BASE_URL}/billers/{biller['id']}/services",
        json=service_data,
    )

    assert response.status_code == 400


def test_get_service_of_disabled_biller(
    client,
    biller,
    service,
):
    response = client.patch(
        f"{BASE_URL}/billers/{biller['id']}/disable"
    )

    assert response.status_code == 200

    response = client.get(
        f"{BASE_URL}/services/{service['id']}"
    )

    assert response.status_code == 404


# ==================== Audit Tests ====================


def get_audit_log(db, action):
    return (
        db.query(AuditLog)
        .filter(AuditLog.action == action)
        .one()
    )


def assert_audit_actor(log, entity_type, entity_id):
    assert str(log.actor_id) == ADMIN_ID
    assert log.actor_role == "ADMIN"
    assert log.entity_type == entity_type
    assert str(log.entity_id) == entity_id


def test_create_biller_audit(engine, biller):
    with Session(engine) as db:
        log = get_audit_log(db, "CREATE_BILLER")

        assert_audit_actor(log, "BILLER", biller["id"])

        assert log.metadata_json["before"] is None
        assert log.metadata_json["after"]["name"] == "ElectroCo"
        assert log.metadata_json["after"]["is_active"] is True


def test_update_biller_audit(client, engine, biller):
    response = client.patch(
        f"{BASE_URL}/billers/{biller['id']}",
        json={"name": "Updated ElectroCo"},
    )

    assert response.status_code == 200

    with Session(engine) as db:
        log = get_audit_log(db, "UPDATE_BILLER")

        assert_audit_actor(log, "BILLER", biller["id"])

        assert log.metadata_json["before"]["name"] == "ElectroCo"
        assert (
            log.metadata_json["after"]["name"]
            == "Updated ElectroCo"
        )


def test_disable_biller_audit(client, engine, biller):
    response = client.patch(
        f"{BASE_URL}/billers/{biller['id']}/disable"
    )

    assert response.status_code == 200

    with Session(engine) as db:
        log = get_audit_log(db, "DISABLE_BILLER")

        assert_audit_actor(log, "BILLER", biller["id"])

        assert log.metadata_json["before"]["is_active"] is True
        assert log.metadata_json["after"]["is_active"] is False


def test_create_service_audit(engine, service):
    with Session(engine) as db:
        log = get_audit_log(db, "CREATE_BILLER_SERVICE")

        assert_audit_actor(
            log,
            "BILLER_SERVICE",
            service["id"],
        )

        assert log.metadata_json["before"] is None
        assert log.metadata_json["after"]["name"] == "Electricity"
        assert log.metadata_json["after"]["is_active"] is True


def test_update_service_audit(client, engine, service):
    response = client.patch(
        f"{BASE_URL}/services/{service['id']}",
        json={"name": "Updated Electricity"},
    )

    assert response.status_code == 200

    with Session(engine) as db:
        log = get_audit_log(db, "UPDATE_BILLER_SERVICE")

        assert_audit_actor(
            log,
            "BILLER_SERVICE",
            service["id"],
        )

        assert log.metadata_json["before"]["name"] == "Electricity"
        assert (
            log.metadata_json["after"]["name"]
            == "Updated Electricity"
        )


def test_disable_service_audit(client, engine, service):
    response = client.patch(
        f"{BASE_URL}/services/{service['id']}/disable"
    )

    assert response.status_code == 200

    with Session(engine) as db:
        log = get_audit_log(db, "DISABLE_BILLER_SERVICE")

        assert_audit_actor(
            log,
            "BILLER_SERVICE",
            service["id"],
        )

        assert log.metadata_json["before"]["is_active"] is True
        assert log.metadata_json["after"]["is_active"] is False


def test_duplicate_biller_does_not_create_audit(
    client,
    engine,
    biller,
    biller_data,
):
    response = client.post(
        f"{BASE_URL}/billers",
        json=biller_data,
    )

    assert response.status_code == 400

    with Session(engine) as db:
        assert db.query(AuditLog).count() == 1


def test_audit_failure_rolls_back_biller_creation(
    client,
    engine,
    biller_data,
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
        response = client.post(
            f"{BASE_URL}/billers",
            json=biller_data,
        )

    assert response.status_code == 500

    with Session(engine) as db:
        assert db.query(Biller).count() == 0
        assert db.query(AuditLog).count() == 0


def test_audit_failure_rolls_back_biller_update(
    client,
    engine,
    biller,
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
            f"{BASE_URL}/billers/{biller['id']}",
            json={"name": "Updated ElectroCo"},
        )

    assert response.status_code == 500

    with Session(engine) as db:
        item = db.get(Biller, biller["id"])

        assert item.name == "ElectroCo"
        assert db.query(AuditLog).count() == 1