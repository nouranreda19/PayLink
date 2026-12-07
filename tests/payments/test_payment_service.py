from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.modules.payments.models import BillInquiry, PaymentStateHistory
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


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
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
    service, db, _, _, biller, catalog, _, _, _ = wiring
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
    assert res.fee_amount == Decimal("5.00")
    assert res.total_amount == Decimal("125.00")
    assert db.query(BillInquiry).count() == 1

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
            inquiry_id=inq.inquiry_id,
            customer_id=CUST_ID,
            wallet_id=WALLET_ID,
            amount=Decimal("105.00"),
            agent_id=AGENT_ID,
            agent_wallet_id=AGENT_WALLET_ID,
        ),
    )

    assert payment.status == "Completed"
    assert payment.biller_ref == "BILLER-REF-001"
    assert payment.commission_amount == Decimal("1.00")
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("395.00")
    assert wallet.held[UUID(WALLET_ID)] == Decimal("0.00")
    assert wallet.balances[UUID(AGENT_WALLET_ID)] == Decimal("1.00")
    assert len(audit.records) == 1

    history = db.query(PaymentStateHistory).all()
    assert [h.to_state for h in history] == ["FundsHeld", "SentToBiller", "Completed"]


def test_pay_bill_refusal_triggers_auto_refund(wiring):
    service, db, _, wallet, biller, _, _, _, _ = wiring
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
            inquiry_id=inq.inquiry_id,
            customer_id=CUST_ID,
            wallet_id=WALLET_ID,
            amount=Decimal("105.00"),
        ),
    )

    assert payment.status == "Refunded"
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("500.00")
    assert wallet.held[UUID(WALLET_ID)] == Decimal("0.00")

    history = db.query(PaymentStateHistory).all()
    assert [h.to_state for h in history] == ["FundsHeld", "SentToBiller", "Failed", "Refunded"]


def test_pay_bill_fraud_block_rejects_without_holding_funds(wiring):
    service, _, _, wallet, biller, _, _, fraud, _ = wiring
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
            inquiry_id=inq.inquiry_id,
            customer_id=CUST_ID,
            wallet_id=WALLET_ID,
            amount=Decimal("105.00"),
        ),
    )

    assert payment.status == "Rejected"
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("500.00")
    assert len(biller.pay_calls) == 0


def test_idempotency_replay_conflict_and_expiry(wiring):
    service, _, clock, wallet, biller, _, _, _, _ = wiring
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
        inquiry_id=inq.inquiry_id,
        customer_id=CUST_ID,
        wallet_id=WALLET_ID,
        amount=Decimal("105.00"),
    )

    first = service.pay_bill(idempotency_key="idem-replay-1", req=req)
    second = service.pay_bill(idempotency_key="idem-replay-1", req=req)

    assert first.reference == second.reference
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("395.00")
    assert len(biller.pay_calls) == 1

    different_req = PayBillRequest(
        inquiry_id=inq.inquiry_id,
        customer_id=CUST_ID,
        wallet_id=WALLET_ID,
        amount=Decimal("200.00"),
    )
    with pytest.raises(IdempotencyConflictError):
        service.pay_bill(idempotency_key="idem-replay-1", req=different_req)

    clock.advance(hours=25)
    third = service.pay_bill(idempotency_key="idem-replay-1", req=req)
    assert third.reference != first.reference
    assert len(biller.pay_calls) == 2
