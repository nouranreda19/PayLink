
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.modules.payments.commands import (
    ExpireCallbackDeadlineCommand,
    HandleBillerCallbackCommand,
    RetryUnknownPaymentCommand,
)
from app.modules.payments.models import BillerCallback, Payment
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
def env():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    db = sessionmaker(bind=engine)()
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

    yield service, db, clock, wallet, biller
    db.close()


def _create_timeout_payment(
    service: PaymentService,
    biller: FakeBillerPort,
    key: str,
) -> str:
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
            customer_id=CUST_ID,
            biller_id=inq.biller_id,
            service_id=inq.service_id,
            customer_inputs=inq.customer_inputs,
            bill_amount=inq.bill_amount,
            total_amount=inq.total_amount,
        ),
    )

    assert res.state == "Unknown"
    return res.reference


def test_retry_unknown_payment_backoff_and_eventual_confirmation(env):
    service, db, clock, wallet, biller = env
    ref = _create_timeout_payment(service, biller, "idem-retry-1")

    # Attempt 1 at +1m: still TIMEOUT -> retry_count=1
    clock.advance(minutes=1)
    biller.next_query_status = BillerPayStatus.TIMEOUT
    RetryUnknownPaymentCommand(service, ref).execute()

    payment = db.query(Payment).filter(Payment.reference == ref).one()
    assert payment.state == "Unknown"
    assert payment.retry_count == 1

    # Attempt 2 at +5m: CONFIRMED -> Completed & funds captured
    clock.advance(minutes=4)
    biller.next_query_status = BillerPayStatus.CONFIRMED
    RetryUnknownPaymentCommand(service, ref).execute()

    db.refresh(payment)
    assert payment.state == "Completed"
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("395.00")
    assert wallet.held[UUID(WALLET_ID)] == Decimal("0.00")


def test_retry_exhaustion_leaves_unknown_for_reconciliation(env):
    service, db, clock, wallet, biller = env
    ref = _create_timeout_payment(service, biller, "idem-exhaust-1")
    biller.next_query_status = BillerPayStatus.TIMEOUT

    for minute_mark in (1, 5, 15):
        clock.advance(minutes=minute_mark)
        RetryUnknownPaymentCommand(service, ref).execute()

    payment = db.query(Payment).filter(Payment.reference == ref).one()
    assert payment.state == "Unknown"
    assert payment.retry_count == 3
    assert wallet.held[UUID(WALLET_ID)] == Decimal("105.00")


def test_callback_and_deadline_expiry(env):
    service, db, clock, wallet, biller = env

    # 1. Async ACCEPTED payment resolved via callback + duplicate ignored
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
            customer_id=CUST_ID,
            biller_id=inq1.biller_id,
            service_id=inq1.service_id,
            customer_inputs=inq1.customer_inputs,
            bill_amount=inq1.bill_amount,
            total_amount=inq1.total_amount,
        ),
    )

    assert p1.state == "SentToBiller"

    # Funds are held once before callback processing.
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("445.00")
    assert wallet.held[UUID(WALLET_ID)] == Decimal("55.00")

    # First successful callback.
    HandleBillerCallbackCommand(
        service=service,
        payment_ref=p1.reference,
        status=BillerPayStatus.CONFIRMED,
        external_ref="TOPUP-CB-77",
        payload_json={"status": "CONFIRMED"},
    ).execute()

    # Duplicate callback with the same payment and external reference.
    HandleBillerCallbackCommand(
        service=service,
        payment_ref=p1.reference,
        status=BillerPayStatus.CONFIRMED,
        external_ref="TOPUP-CB-77",
        payload_json={"status": "CONFIRMED"},
    ).execute()

    rec1 = db.query(Payment).filter(
        Payment.reference == p1.reference
    ).one()

    assert rec1.state == "Completed"

    callbacks = (
        db.query(BillerCallback)
        .filter(BillerCallback.payment_id == rec1.id)
        .all()
    )

    assert len(callbacks) == 2
    assert callbacks[0].is_duplicate is False
    assert callbacks[1].is_duplicate is True

    # The wallet must be captured exactly once.
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("445.00")
    assert wallet.held[UUID(WALLET_ID)] == Decimal("0.00")

    # 2. Second SentToBiller payment expires past 15m callback deadline.
    # It must remain Unknown rather than being automatically refunded.
    biller.next_pay_status = BillerPayStatus.ACCEPTED

    p2 = service.pay_bill(
        idempotency_key="idem-exp-1",
        req=PayBillRequest(
            customer_id=CUST_ID,
            biller_id=BILLER_ID,
            service_id=SERVICE_ID,
            customer_inputs={"phone": "01000000000"},
            bill_amount=Decimal("50.00"),
            total_amount=Decimal("55.00"),
        ),
    )

    clock.advance(minutes=16)
    ExpireCallbackDeadlineCommand(service, p2.reference).execute()

    rec2 = db.query(Payment).filter(
        Payment.reference == p2.reference
    ).one()

    assert rec2.state == "Unknown"
    assert wallet.balances[UUID(WALLET_ID)] == Decimal("390.00")
