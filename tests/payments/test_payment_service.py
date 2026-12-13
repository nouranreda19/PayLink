from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.modules.payments.models import PaymentStateHistory
from app.modules.payments.schemas import InquiryRequest, PayBillRequest
from app.modules.payments.service import IdempotencyConflictError, PaymentService
from app.shared.clock import FakeClock
from app.shared.database import Base
from app.shared.ports.biller_port import BillerPayStatus
from app.shared.ports.catalog_port import CatalogValidationError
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
AGENT_ID = "55555555-5555-5555-5555-555555555555"
AGENT_WALLET_ID = "66666666-6666-6666-6666-666666666666"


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
    db.execute(text("INSERT OR IGNORE INTO users (id) VALUES (:id)"), {"id": AGENT_ID})
    db.execute(
        text("INSERT OR IGNORE INTO wallets (id, user_id) VALUES (:wid, :uid)"),
        {"wid": WALLET_ID, "uid": CUST_ID},
    )
    db.execute(
        text("INSERT OR IGNORE INTO wallets (id, user_id) VALUES (:wid, :uid)"),
        {"wid": AGENT_WALLET_ID, "uid": AGENT_ID},
    )
    db.execute(text("INSERT OR IGNORE INTO billers (id) VALUES (:id)"), {"id": BILLER_ID})
    db.execute(
        text("INSERT OR IGNORE INTO biller_services (id, biller_id) VALUES (:sid, :bid)"),
        {"sid": SERVICE_ID, "bid": BILLER_ID},
    )
    db.commit()


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    Session = sessionmaker(bind=engine)
    session = Session()
    _seed_reference_tables(session)
    Base.metadata.create_all(bind=engine)
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def wiring(db_session):
    clock = FakeClock()
    wallet = FakeWalletPort()
    wallet.balances[UUID(WALLET_ID)] = Decimal("500.00")
    wallet.balances[UUID(AGENT_WALLET_ID)] = Decimal("0.00")
    biller = FakeBillerPort()
    catalog = FakeCatalogPort()
    fee = FakeFeePort()
    fraud = FakeFraudPort()
    audit = FakeAuditService()

    service = PaymentService(
        db=db_session,
        clock=clock,
        wallet_port=wallet,
        biller_port=biller,
        catalog_port=catalog,
        fee_port=fee,
        fraud_port=fraud,
        audit_service=audit,
    )
    return service, db_session, clock, wallet, biller, catalog, fee, fraud, audit


def test_inquire_bill_success_and_disabled_biller(wiring):
    service, _, _, _, biller, catalog, _, _, _ = wiring
    biller.next_inquiry_amount = Decimal("120.00")

    res = service.inquire_bill(
        InquiryRequest(
            customer_id=CUST_ID,
            biller_id=BILLER_ID,
            service_id=SERVICE_ID,
            input_fields={"account_number": "12345"},
        )
    )
    assert res.bill_amount == Decimal("120.00")
    assert res.service_fee == Decimal("5.00")
    assert res.total_amount == Decimal("125.00")

    catalog.is_active = False
    with pytest.raises(CatalogValidationError):
        service.inquire_bill(
            InquiryRequest(
                customer_id=CUST_ID,
                biller_id=BILLER_ID,
                service_id=SERVICE_ID,
                input_fields={"account_number": "12345"},
            )
        )


def test_pay_bill_happy_path_and_agent_commission(wiring):
    service, db, _, wallet, biller, _, _, _, audit = wiring
    biller.next_inquiry_amount = Decimal("100.00")
    biller.next_pay_status = BillerPayStatus.CONFIRMED

    inq = service.inquire_bill(
        InquiryRequest(
            customer_id=CUST_ID,
            biller_id=BILLER_ID,
            service_id=SERVICE_ID,
            input_fields={"account_number": "12345"},
        )
    )

    payment = service.pay_bill(
        idempotency_key="idem-happy-1",
        req=PayBillRequest(
            customer_id=CUST_ID,
            biller_id=inq.biller_id,
            service_id=inq.service_id,
            customer_inputs=inq.customer_inputs,
            bill_amount=inq.bill_amount,
            total_amount=inq.total_amount,
            agent_id=AGENT_ID,
        ),
    )

    assert payment.state == "Completed"
    assert payment.agent_commission == Decimal("1.00")
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("395.00")
    assert wallet.held[UUID(WALLET_ID)] == Decimal("0.00")
    assert wallet.balances[UUID(AGENT_WALLET_ID)] == Decimal("1.00")

    assert len(wallet.credit_calls) == 1

    commission_call = wallet.credit_calls[0]

    assert commission_call["wallet_id"] == UUID(AGENT_WALLET_ID)
    assert commission_call["amount"] == payment.agent_commission
    assert commission_call["reason"] == (
        f"Agent commission for {payment.reference}"
    )
    assert commission_call["payment_ref"] == payment.reference
    assert commission_call["entry_type"] == "COMMISSION_CREDIT"


    assert len(audit.records) == 1

    audit_record = audit.records[0]
    assert audit_record["action"] == "PAYMENT_COMPLETED"
    assert audit_record["actor"].actor_id == AGENT_ID
    assert audit_record["actor"].actor_role == "AGENT"
    assert audit_record["entity_ref"].entity_type == "PAYMENT"
    assert isinstance(audit_record["entity_ref"].entity_id, UUID)
    assert audit_record["amount"] == Decimal("105.00")
    assert audit_record["reason"]
    assert audit_record["metadata"]["reference"] == payment.reference
    assert audit_record["metadata"]["state"] == "Completed"

    history = db.query(PaymentStateHistory).order_by(PaymentStateHistory.changed_at).all()
    assert [h.to_state for h in history] == [
        "Initiated",
        "FundsHeld",
        "SentToBiller",
        "Completed",
    ]


def test_pay_bill_refusal_triggers_auto_refund(wiring):
    service, db, _, wallet, biller, _, _, _, audit = wiring
    biller.next_inquiry_amount = Decimal("100.00")
    biller.next_pay_status = BillerPayStatus.REFUSED

    inq = service.inquire_bill(
        InquiryRequest(
            customer_id=CUST_ID,
            biller_id=BILLER_ID,
            service_id=SERVICE_ID,
            input_fields={"account_number": "12345"},
        )
    )

    payment = service.pay_bill(
        idempotency_key="idem-refuse-1",
        req=PayBillRequest(
            customer_id=CUST_ID,
            biller_id=inq.biller_id,
            service_id=inq.service_id,
            customer_inputs=inq.customer_inputs,
            bill_amount=inq.bill_amount,
            total_amount=inq.total_amount,
        ),
    )

    assert payment.state == "Refunded"
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("500.00")
    assert wallet.held[UUID(WALLET_ID)] == Decimal("0.00")

    assert len(audit.records) == 1

    audit_record = audit.records[0]
    assert audit_record["action"] == "PAYMENT_REFUNDED"
    assert audit_record["actor"].actor_id == CUST_ID
    assert audit_record["actor"].actor_role == "CUSTOMER"
    assert audit_record["entity_ref"].entity_type == "PAYMENT"
    assert isinstance(audit_record["entity_ref"].entity_id, UUID)
    assert audit_record["amount"] == Decimal("105.00")
    assert audit_record["reason"]
    assert audit_record["metadata"]["reference"] == payment.reference
    assert audit_record["metadata"]["state"] == "Refunded"

    history = db.query(PaymentStateHistory).order_by(PaymentStateHistory.changed_at).all()
    assert [h.to_state for h in history] == [
        "Initiated",
        "FundsHeld",
        "SentToBiller",
        "Failed",
        "Refunded",
    ]


def test_pay_bill_fraud_block_rejects_without_holding_funds(wiring):
    service, _, _, wallet, biller, _, _, fraud, audit = wiring
    biller.next_inquiry_amount = Decimal("100.00")
    fraud.passed = False

    inq = service.inquire_bill(
        InquiryRequest(
            customer_id=CUST_ID,
            biller_id=BILLER_ID,
            service_id=SERVICE_ID,
            input_fields={"account_number": "12345"},
        )
    )

    payment = service.pay_bill(
        idempotency_key="idem-fraud-1",
        req=PayBillRequest(
            customer_id=CUST_ID,
            biller_id=inq.biller_id,
            service_id=inq.service_id,
            customer_inputs=inq.customer_inputs,
            bill_amount=inq.bill_amount,
            total_amount=inq.total_amount,
        ),
    )

    assert payment.state == "Rejected"
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("500.00")
    assert len(biller.pay_calls) == 0

    assert len(audit.records) == 1

    audit_record = audit.records[0]
    assert audit_record["action"] == "PAYMENT_REJECTED"
    assert audit_record["actor"].actor_id == CUST_ID
    assert audit_record["actor"].actor_role == "CUSTOMER"
    assert audit_record["entity_ref"].entity_type == "PAYMENT"
    assert isinstance(audit_record["entity_ref"].entity_id, UUID)
    assert audit_record["amount"] == Decimal("105.00")
    assert audit_record["reason"]
    assert audit_record["metadata"]["reference"] == payment.reference
    assert audit_record["metadata"]["state"] == "Rejected"


def test_idempotency_replay_and_conflict(wiring):
    service, _, _, wallet, biller, _, _, _, _ = wiring
    biller.next_inquiry_amount = Decimal("100.00")
    biller.next_pay_status = BillerPayStatus.CONFIRMED

    inq = service.inquire_bill(
        InquiryRequest(
            customer_id=CUST_ID,
            biller_id=BILLER_ID,
            service_id=SERVICE_ID,
            input_fields={"account_number": "12345"},
        )
    )

    req = PayBillRequest(
        customer_id=CUST_ID,
        biller_id=inq.biller_id,
        service_id=inq.service_id,
        customer_inputs=inq.customer_inputs,
        bill_amount=inq.bill_amount,
        total_amount=inq.total_amount,
    )

    first = service.pay_bill(idempotency_key="idem-replay-1", req=req)
    second = service.pay_bill(idempotency_key="idem-replay-1", req=req)

    assert first.reference == second.reference
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("395.00")
    assert len(biller.pay_calls) == 1

    different_req = PayBillRequest(
        customer_id=CUST_ID,
        biller_id=inq.biller_id,
        service_id=inq.service_id,
        customer_inputs=inq.customer_inputs,
        bill_amount=Decimal("200.00"),
        total_amount=Decimal("205.00"),
    )
    with pytest.raises(IdempotencyConflictError):
        service.pay_bill(idempotency_key="idem-replay-1", req=different_req)