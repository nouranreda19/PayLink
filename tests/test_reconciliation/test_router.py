from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.modules.accounts_wallet.models import User
from app.modules.biller_catalog.models import Biller
from app.modules.payments.models import Payment
from app.modules.reconciliation.models import (
    ReconciliationItem,
    SettlementFile,
)
from app.modules.reconciliation.router import router
from app.modules.reconciliation.storage import SettlementStorage
from app.shared.database import get_db
from app.shared.security.dependencies import get_current_user

BASE_URL = "/api/v1/reconciliation"

SUPPORT_ID = str(uuid4())

VALID_CSV = (
    "payment_reference,amount,status\n"
    "PAY-001,100.00,Completed\n"
)


@pytest.fixture
def engine():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Biller.__table__.create(test_engine)
    Payment.__table__.create(test_engine)
    SettlementFile.__table__.create(test_engine)
    ReconciliationItem.__table__.create(test_engine)

    yield test_engine

    test_engine.dispose()


@pytest.fixture
def biller(engine):
    biller_id = str(uuid4())

    with Session(engine) as db:
        item = Biller(
            id=biller_id,
            code="ELECTRO_CO",
            name="ElectroCo",
            protocol="REST",
            is_active=True,
            fee_type="fixed",
            fixed_fee=Decimal("2.50"),
            percentage_rate=Decimal(0),
            min_fee=Decimal(0),
            commission_rate=Decimal("0.40"),
        )

        db.add(item)
        db.commit()

    return biller_id


@pytest.fixture(autouse=True)
def publisher(monkeypatch):
    mock = MagicMock()
    monkeypatch.setattr(
        "app.modules.reconciliation.router.ReconciliationPublisher",
        lambda: mock,
    )
    return mock


@pytest.fixture
def client(engine, tmp_path, monkeypatch):
    app = FastAPI()
    app.include_router(router)

    monkeypatch.setattr(
        "app.modules.reconciliation.router.SettlementStorage",
        lambda: SettlementStorage(str(tmp_path)),
    )

    def override_db():
        with Session(engine) as db:
            yield db

    def override_current_user():
        return User(
            id=SUPPORT_ID,
            role="SUPPORT",
            status="ACTIVE",
        )

    app.dependency_overrides[get_db] = override_db

    app.dependency_overrides[get_current_user] = (
        override_current_user
    )

    with TestClient(app) as test_client:
        yield test_client


def upload_file(
    client,
    biller_id,
    content=VALID_CSV,
    file_name="settlement.csv",
):
    return client.post(
        f"{BASE_URL}/upload",
        data={
            "biller_id": biller_id,
            "settlement_date": "2026-12-14",
        },
        files={
            "file": (
                file_name,
                content,
                "text/csv",
            ),
        },
    )


@pytest.fixture
def uploaded_file(client, biller):
    response = upload_file(client, biller)

    assert response.status_code == 201

    return response.json()["id"]


# ==================== Upload Tests ====================


def test_upload_valid_csv(client, biller, engine, tmp_path):
    response = upload_file(client, biller)

    assert response.status_code == 201

    result = response.json()

    assert result["biller_id"] == biller
    assert result["file_name"] == "settlement.csv"

    saved_file = tmp_path / f"{result['id']}.csv"

    assert saved_file.exists()
    assert saved_file.read_text(encoding="utf-8") == VALID_CSV

    with Session(engine) as db:
        assert db.get(SettlementFile, result["id"]) is not None


def test_upload_invalid_csv(client, biller, engine):
    response = upload_file(
        client,
        biller,
        content="reference,value\nPAY-001,100",
    )

    assert response.status_code == 400

    with Session(engine) as db:
        assert db.query(SettlementFile).count() == 0


def test_upload_duplicate_references(client, biller):
    content = (
        "payment_reference,amount,status\n"
        "PAY-001,100.00,Completed\n"
        "PAY-001,100.00,Completed\n"
    )

    response = upload_file(
        client,
        biller,
        content=content,
    )

    assert response.status_code == 400


def test_upload_biller_not_found(client):
    response = upload_file(
        client,
        str(uuid4()),
    )

    assert response.status_code == 404


def test_upload_invalid_file_type(client, biller):
    response = upload_file(
        client,
        biller,
        file_name="settlement.txt",
    )

    assert response.status_code == 400


# ==================== Run Tests ====================


def test_run_reconciliation(client, uploaded_file):
    response = client.post(
        f"{BASE_URL}/{uploaded_file}/run"
    )

    assert response.status_code == 200

    result = response.json()

    assert result["total_payments"] == 1
    assert result["matched"] == 0
    assert result["discrepancies"] == 1

    assert (
        result["items"][0]["resolution_status"]
        == "MISSING_IN_PAYLINK"
    )


def test_run_file_not_found(client):
    response = client.post(
        f"{BASE_URL}/{uuid4()}/run"
    )

    assert response.status_code == 404


def test_run_repeated_execution(
    client,
    uploaded_file,
    engine,
):
    first = client.post(
        f"{BASE_URL}/{uploaded_file}/run"
    )

    second = client.post(
        f"{BASE_URL}/{uploaded_file}/run"
    )

    assert first.status_code == 200
    assert second.status_code == 200

    with Session(engine) as db:
        count = (
            db.query(ReconciliationItem)
            .filter(
                ReconciliationItem.settlement_file_id
                == uploaded_file
            )
            .count()
        )

        assert count == 1


# ==================== Report Tests ====================


def test_get_report(client, uploaded_file):
    run_response = client.post(
        f"{BASE_URL}/{uploaded_file}/run"
    )

    assert run_response.status_code == 200

    response = client.get(
        f"{BASE_URL}/{uploaded_file}/report"
    )

    assert response.status_code == 200
    assert response.json() == run_response.json()


def test_report_file_not_found(client):
    response = client.get(
        f"{BASE_URL}/{uuid4()}/report"
    )

    assert response.status_code == 404


# ==================== Authorization Tests ====================


def test_unauthenticated_user(client, biller):
    client.app.dependency_overrides.pop(
        get_current_user
    )

    response = upload_file(client, biller)

    assert response.status_code == 401


def test_unauthorized_role(client, biller):
    def override_customer():
        return User(
            id=str(uuid4()),
            role="CUSTOMER",
            status="ACTIVE",
        )

    client.app.dependency_overrides[get_current_user] = (
        override_customer
    )

    response = upload_file(client, biller)

    assert response.status_code == 403

def create_payment(
    engine,
    biller_id,
    reference="PAY-001",
    state="Completed",
    amount="100.00",
):
    payment_id = str(uuid4())

    now = datetime(
        2026, 12, 14, 10, 0,
        tzinfo=UTC,
    )

    with Session(engine) as db:
        payment = Payment(
            id=payment_id,
            reference=reference,
            idempotency_key=str(uuid4()),
            request_hash="test-request-hash",
            customer_id=str(uuid4()),
            biller_id=biller_id,
            service_id=str(uuid4()),
            customer_inputs={},
            bill_amount=Decimal(amount),
            service_fee=Decimal("2.50"),
            total_amount=(
                Decimal(amount) + Decimal("2.50")
            ),
            agent_commission=Decimal("0.00"),
            state=state,
            created_at=now,
            updated_at=now,
        )

        db.add(payment)
        db.commit()

    return payment_id


def test_run_with_matching_payment(
    client,
    biller,
    engine,
    uploaded_file,
):
    payment_id = create_payment(engine, biller)

    response = client.post(
        f"{BASE_URL}/{uploaded_file}/run"
    )

    assert response.status_code == 200

    result = response.json()

    assert result["total_payments"] == 1
    assert result["matched"] == 1
    assert result["discrepancies"] == 0

    item = result["items"][0]

    assert item["payment_id"] == payment_id
    assert item["resolution_status"] == "MATCHED"


def test_run_with_amount_mismatch(
    client,
    biller,
    engine,
    uploaded_file,
):
    create_payment(
        engine,
        biller,
        amount="150.00",
    )

    response = client.post(
        f"{BASE_URL}/{uploaded_file}/run"
    )

    assert response.status_code == 200

    result = response.json()

    assert result["matched"] == 0
    assert result["discrepancies"] == 1

    assert (
        result["items"][0]["resolution_status"]
        == "AMOUNT_MISMATCH"
    )


@pytest.mark.parametrize(
    "payment_state",
    ["Failed", "Refunded"],
)
def test_hard_case_7(
    client,
    biller,
    engine,
    uploaded_file,
    payment_state,
):
    payment_id = create_payment(
        engine,
        biller,
        state=payment_state,
    )

    response = client.post(
        f"{BASE_URL}/{uploaded_file}/run"
    )

    assert response.status_code == 200

    result = response.json()

    assert result["discrepancies"] == 1

    assert (
        result["items"][0]["resolution_status"]
        == "SUPPORT_REVIEW"
    )

    with Session(engine) as db:
        payment = db.get(Payment, payment_id)

        assert payment.state == payment_state


def test_payment_from_another_biller_is_ignored(
    client,
    engine,
    uploaded_file,
):
    create_payment(
        engine,
        biller_id=str(uuid4()),
    )

    response = client.post(
        f"{BASE_URL}/{uploaded_file}/run"
    )

    assert response.status_code == 200

    result = response.json()

    assert result["matched"] == 0

    assert (
        result["items"][0]["resolution_status"]
        == "MISSING_IN_PAYLINK"
    )


def test_unknown_payment_flagged_for_resolution(
    client,
    biller,
    engine,
    uploaded_file,
):
    payment_id = create_payment(
        engine,
        biller,
        state="Unknown",
    )

    response = client.post(
        f"{BASE_URL}/{uploaded_file}/run"
    )

    assert response.status_code == 200

    assert (
        response.json()["items"][0]["resolution_status"]
        == "RESOLVE_COMPLETED"
    )

    with Session(engine) as db:
        payment = db.get(Payment, payment_id)

        assert payment.state == "Unknown"

def test_report_before_reconciliation(
    client,
    uploaded_file,
):
    response = client.get(
        f"{BASE_URL}/{uploaded_file}/report"
    )

    assert response.status_code == 409


def test_empty_processed_report(client, biller):
    response = upload_file(
        client,
        biller,
        content="payment_reference,amount,status\n",
    )

    assert response.status_code == 201

    file_id = response.json()["id"]

    run_response = client.post(
        f"{BASE_URL}/{file_id}/run"
    )

    assert run_response.status_code == 200

    report = client.get(
        f"{BASE_URL}/{file_id}/report"
    )

    assert report.status_code == 200
    assert report.json()["total_payments"] == 0
    assert report.json()["discrepancies"] == 0


def test_upload_publishes_after_persistence(client, biller, engine, tmp_path, publisher):
    verified = []

    def verify_saved(event):
        assert (tmp_path / f"{event.settlement_file_id}.csv").read_text(
            encoding="utf-8"
        ) == VALID_CSV
        with Session(engine) as db:
            assert db.get(SettlementFile, event.settlement_file_id) is not None

        verified.append(event.settlement_file_id)

    publisher.publish_settlement_received.side_effect = verify_saved
    response = upload_file(client, biller)
    assert response.status_code == 201
    publisher.publish_settlement_received.assert_called_once()
    event = publisher.publish_settlement_received.call_args.args[0]
    assert event.settlement_file_id == response.json()["id"]
    assert event.to_dict()["event_type"] == "SettlementFileReceived"
    assert verified == [event.settlement_file_id]


@pytest.mark.parametrize("content,file_name", [
    ("reference,value\nPAY-001,100", "settlement.csv"),
    (VALID_CSV, "settlement.txt"),
    (VALID_CSV + "PAY-001,100.00,Completed\n", "settlement.csv"),
])
def test_invalid_upload_does_not_publish(client, biller, publisher, content, file_name):
    response = upload_file(client, biller, content=content, file_name=file_name)
    assert response.status_code == 400
    publisher.publish_settlement_received.assert_not_called()


def test_publish_failure_preserves_upload(client, biller, engine, tmp_path, publisher):
    publisher.publish_settlement_received.side_effect = RuntimeError("Broker unavailable")
    response = upload_file(client, biller)
    assert response.status_code == 201
    file_id = response.json()["id"]
    publisher.publish_settlement_received.assert_called_once()
    assert (tmp_path / f"{file_id}.csv").exists()
    with Session(engine) as db:
        assert db.get(SettlementFile, file_id) is not None
    assert client.get(f"{BASE_URL}/{file_id}/report").status_code == 409
    assert client.post(f"{BASE_URL}/{file_id}/run").status_code == 200
