from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.modules.payments.commands import (
    ExpireCallbackDeadlineCommand,
    HandleBillerCallbackCommand,
    RetryUnknownPaymentCommand,
)
from app.modules.payments.models import Payment
from app.modules.payments.schemas import InquiryRequest, PayBillRequest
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
def env():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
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
    yield service, db, clock, wallet, biller
    db.close()


def _create_timeout_payment(service: PaymentService, biller: FakeBillerPort, key: str) -> str:
    biller.next_inquiry_amount = Decimal("100.00")
    biller.next_pay_status = BillerPayStatus.TIMEOUT
    inq = service.inquire_bill(
        InquiryRequest(
            customer_id=CUST_ID,
            biller_id=BILLER_ID,
            service_id=SERVICE_ID,
            input_fields={"account_number": "12345"},
        )
    )
    res = service.pay_bill(
        idempotency_key=key,
        req=PayBillRequest(
            inquiry_id=inq.inquiry_id,
            customer_id=CUST_ID,
            wallet_id=WALLET_ID,
            amount=Decimal("105.00"),
        ),
    )
    assert res.status == "Unknown"
    return res.reference


def test_retry_unknown_payment_backoff_and_eventual_confirmation(env):
    service, db, clock, wallet, biller = env
    ref = _create_timeout_payment(service, biller, "idem-retry-1")

    # Attempt 1 at +2m: still TIMEOUT -> retry_count=1, next_retry_at=+4m
    clock.advance(minutes=2)
    biller.next_query_status = BillerPayStatus.TIMEOUT
    RetryUnknownPaymentCommand(service, ref).execute()

    payment = db.query(Payment).filter(Payment.reference == ref).one()
    assert payment.status == "Unknown"
    assert payment.retry_count == 1

    # Attempt 2 at +4m: CONFIRMED -> Completed & funds captured
    clock.advance(minutes=4)
    biller.next_query_status = BillerPayStatus.CONFIRMED
    biller.next_biller_ref = "BILLER-RECOVERED-99"
    RetryUnknownPaymentCommand(service, ref).execute()

    db.refresh(payment)
    assert payment.status == "Completed"
    assert payment.biller_ref == "BILLER-RECOVERED-99"
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("395.00")
    assert wallet.held[UUID(WALLET_ID)] == Decimal("0.00")


def test_retry_exhaustion_auto_refunds_customer(env):
    service, db, clock, wallet, biller = env
    ref = _create_timeout_payment(service, biller, "idem-exhaust-1")
    biller.next_query_status = BillerPayStatus.TIMEOUT

    for delay in (2, 4, 8):
        clock.advance(minutes=delay)
        RetryUnknownPaymentCommand(service, ref).execute()

    payment = db.query(Payment).filter(Payment.reference == ref).one()
    assert payment.status == "Refunded"
    assert payment.retry_count == 3
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("500.00")


def test_callback_and_deadline_expiry(env):
    service, db, clock, wallet, biller = env

    # 1. Async ACCEPTED payment resolved via late callback
    biller.next_inquiry_amount = Decimal("50.00")
    biller.next_pay_status = BillerPayStatus.ACCEPTED
    inq1 = service.inquire_bill(
        InquiryRequest(
            customer_id=CUST_ID,
            biller_id=BILLER_ID,
            service_id=SERVICE_ID,
            input_fields={"phone": "01000000000"},
        )
    )
    p1 = service.pay_bill(
        idempotency_key="idem-cb-1",
        req=PayBillRequest(
            inquiry_id=inq1.inquiry_id,
            customer_id=CUST_ID,
            wallet_id=WALLET_ID,
            amount=Decimal("55.00"),
        ),
    )
    assert p1.status == "SentToBiller"

    HandleBillerCallbackCommand(
        service=service,
        payment_ref=p1.reference,
        status=BillerPayStatus.CONFIRMED,
        biller_ref="TOPUP-CB-77",
    ).execute()

    rec1 = db.query(Payment).filter(Payment.reference == p1.reference).one()
    assert rec1.status == "Completed"
    assert rec1.biller_ref == "TOPUP-CB-77"

    # 2. Second Unknown payment expires past 15m callback deadline -> auto-refunded
    ref2 = _create_timeout_payment(service, biller, "idem-exp-1")
    clock.advance(minutes=16)
    ExpireCallbackDeadlineCommand(service, ref2).execute()

    rec2 = db.query(Payment).filter(Payment.reference == ref2).one()
    assert rec2.status == "Refunded"
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("445.00")
