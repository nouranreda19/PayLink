from decimal import Decimal
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.modules.payments.router import get_payment_service, router
from app.modules.payments.service import PaymentService
from app.shared.clock import FakeClock
from app.shared.database import Base
from app.shared.ports.biller_port import BillerPayStatus
from tests.payments.fakes import (
    FakeAuditService,
    FakeBillerPort,
    FakeCatalogPort,
    FakeFeePort,
    FakeFraudPort,
    FakeWalletPort,
)

CUST_ID = "11111111-1111-1111-1111-111111111111"
WALLET_ID = "22222222-2222-2222-2222-222222222222"
BILLER_ID = "33333333-3333-3333-3333-333333333333"
SERVICE_ID = "44444444-4444-4444-4444-444444444444"


@pytest.fixture
def api_client():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()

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
        "inquiry_id": inq_data["inquiry_id"],
        "customer_id": CUST_ID,
        "wallet_id": WALLET_ID,
        "amount": "85.00",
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
    assert pay_res.json()["status"] == "Completed"
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("415.00")

    conflict_res = client.post(
        "/api/v1/payments/pay",
        headers={"Idempotency-Key": "http-idem-1"},
        json={**pay_payload, "amount": "99.00"},
    )
    assert conflict_res.status_code == 409

    detail_res = client.get(f"/api/v1/payments/{ref}")
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["reference"] == ref
    assert [s["to_state"] for s in detail["state_history"]] == [
        "FundsHeld",
        "SentToBiller",
        "Completed",
    ]


def test_http_callback_and_due_tasks_sweep(api_client):
    client, biller, wallet, _clock = api_client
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
    inq_id = inq_res.json()["inquiry_id"]

    pay_res = client.post(
        "/api/v1/payments/pay",
        headers={"Idempotency-Key": "http-cb-1"},
        json={
            "inquiry_id": inq_id,
            "customer_id": CUST_ID,
            "wallet_id": WALLET_ID,
            "amount": "45.00",
        },
    )
    ref = pay_res.json()["reference"]
    assert pay_res.json()["status"] == "SentToBiller"

    cb_res = client.post(
        "/api/v1/payments/callbacks/TOPUP_NET",
        json={
            "payment_ref": ref,
            "status": "CONFIRMED",
            "biller_ref": "WEBHOOK-REF-55",
        },
    )
    assert cb_res.status_code == 200
    assert cb_res.json()["status"] == "Completed"
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("455.00")
