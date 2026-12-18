from decimal import Decimal
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.modules.accounts_wallet.models import User
from app.modules.payments.router import get_payment_service, router
from app.modules.payments.service import PaymentService
from app.shared.clock import FakeClock
from app.shared.database import Base
from app.shared.ports.biller_port import BillerPayStatus
from app.shared.security.dependencies import get_current_user
from tests.payments.fakes import (
    FakeAuditService,
    FakeBillerPort,
    FakeCatalogPort,
    FakeFeePort,
    FakeFraudPort,
    FakeWalletPort,
)

CUST_ID = "11111111-1111-1111-1111-111111111111"
OTHER_CUST_ID = "55555555-5555-5555-5555-555555555555"
WALLET_ID = "22222222-2222-2222-2222-222222222222"
BILLER_ID = "33333333-3333-3333-3333-333333333333"
SERVICE_ID = "44444444-4444-4444-4444-444444444444"


def _seed_reference_tables(db) -> None:
    db.execute(text("CREATE TABLE IF NOT EXISTS users (id VARCHAR(36) PRIMARY KEY)"))
    db.execute(
        text(
            "CREATE TABLE IF NOT EXISTS wallets (id VARCHAR(36) PRIMARY KEY, user_id VARCHAR(36) UNIQUE)"
        )
    )
    db.execute(text("CREATE TABLE IF NOT EXISTS billers (id VARCHAR(36) PRIMARY KEY)"))
    db.execute(
        text(
            "CREATE TABLE IF NOT EXISTS biller_services (id VARCHAR(36) PRIMARY KEY, biller_id VARCHAR(36))"
        )
    )
    db.execute(text("INSERT OR IGNORE INTO users (id) VALUES (:id)"), {"id": CUST_ID})
    db.execute(
        text("INSERT OR IGNORE INTO wallets (id, user_id) VALUES (:wid, :uid)"),
        {"wid": WALLET_ID, "uid": CUST_ID},
    )
    db.execute(text("INSERT OR IGNORE INTO billers (id) VALUES (:id)"), {"id": BILLER_ID})
    db.execute(
        text("INSERT OR IGNORE INTO biller_services (id, biller_id) VALUES (:sid, :bid)"),
        {"sid": SERVICE_ID, "bid": BILLER_ID},
    )
    db.commit()


@pytest.fixture
def api_client():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Session = sessionmaker(bind=engine)
    db = Session()
    _seed_reference_tables(db)
    Base.metadata.create_all(bind=engine)

    clock = FakeClock()
    wallet = FakeWalletPort()
    wallet.balances[UUID(WALLET_ID)] = Decimal("500.00")
    biller = FakeBillerPort()
    service = PaymentService(
        db=db,
        clock=clock,
        wallet_port=wallet,
        biller_port=biller,
        catalog_port=FakeCatalogPort(),
        fee_port=FakeFeePort(),
        fraud_port=FakeFraudPort(),
        audit_service=FakeAuditService(),
    )

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_payment_service] = lambda: service

    with TestClient(app) as client:
        yield client, biller, wallet, clock

    db.close()


def test_http_inquire_pay_idempotency_and_lookup(api_client):
    client, biller, wallet, _ = api_client
    biller.next_inquiry_amount = Decimal("80.00")
    biller.next_pay_status = BillerPayStatus.CONFIRMED

    inq_res = client.post(
        "/api/v1/payments/inquire",
        json={
            "customer_id": CUST_ID,
            "biller_id": BILLER_ID,
            "service_id": SERVICE_ID,
            "input_fields": {"account_number": "98765"},
        },
    )
    assert inq_res.status_code == 200
    inq_data = inq_res.json()
    assert Decimal(inq_data["total_amount"]) == Decimal("85.00")

    pay_payload = {
        "customer_id": CUST_ID,
        "biller_id": BILLER_ID,
        "service_id": SERVICE_ID,
        "customer_inputs": {"account_number": "98765"},
        "bill_amount": "80.00",
        "total_amount": "85.00",
    }

    missing_hdr = client.post("/api/v1/payments/pay", json=pay_payload)
    assert missing_hdr.status_code == 422

    pay_res = client.post(
        "/api/v1/payments/pay",
        headers={"Idempotency-Key": "http-idem-1"},
        json=pay_payload,
    )
    assert pay_res.status_code == 201
    ref = pay_res.json()["reference"]
    assert pay_res.json()["state"] == "Completed"
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("415.00")

    conflict_res = client.post(
        "/api/v1/payments/pay",
        headers={"Idempotency-Key": "http-idem-1"},
        json={**pay_payload, "bill_amount": "99.00", "total_amount": "104.00"},
    )
    assert conflict_res.status_code == 409

    # 1. من غير JWT -> 401 Unauthorized
    unauth_res = client.get(f"/api/v1/payments/{ref}")
    assert unauth_res.status_code == 401
    assert client.get("/api/v1/payments/search").status_code == 401

    # 2. عميل تاني غير صاحب العملية -> 403 Forbidden
    client.app.dependency_overrides[get_current_user] = lambda: User(
        id=OTHER_CUST_ID,
        role="customer",
    )
    forbidden_res = client.get(f"/api/v1/payments/{ref}")
    assert forbidden_res.status_code == 403
    other_search = client.get("/api/v1/payments/search", params={"reference": ref})
    assert other_search.status_code == 200
    assert other_search.json()["total"] == 0
    forbidden_search = client.get(
        "/api/v1/payments/search", params={"customer_id": CUST_ID}
    )
    assert forbidden_search.status_code == 403

    # 3. صاحب العملية نفسه -> 200 OK
    client.app.dependency_overrides[get_current_user] = lambda: User(
        id=CUST_ID,
        role="customer",
    )
    detail_res = client.get(f"/api/v1/payments/{ref}")
    assert detail_res.status_code == 200
    owner_search = client.get("/api/v1/payments/search", params={"reference": ref})
    assert owner_search.status_code == 200
    assert owner_search.json()["total"] == 1
    assert owner_search.json()["items"][0]["reference"] == ref
    detail = detail_res.json()
    assert detail["reference"] == ref
    assert [s["to_state"] for s in detail["state_history"]] == [
        "Initiated",
        "FundsHeld",
        "SentToBiller",
        "Completed",
    ]

    # 4. موظف Support -> 200 OK
    client.app.dependency_overrides[get_current_user] = lambda: User(
        id="99999999-9999-9999-9999-999999999999",
        role="support",
    )
    support_res = client.get(f"/api/v1/payments/{ref}")
    assert support_res.status_code == 200
    support_search = client.get("/api/v1/payments/search", params={"reference": ref})
    assert support_search.status_code == 200
    assert support_search.json()["total"] == 1


def test_http_callback_and_due_tasks_sweep(api_client):
    client, biller, _wallet, _clock = api_client
    biller.next_inquiry_amount = Decimal("40.00")
    biller.next_pay_status = BillerPayStatus.ACCEPTED

    inq_res = client.post(
        "/api/v1/payments/inquire",
        json={
            "customer_id": CUST_ID,
            "biller_id": BILLER_ID,
            "service_id": SERVICE_ID,
            "input_fields": {"phone": "01012345678"},
        },
    )
    assert inq_res.status_code == 200