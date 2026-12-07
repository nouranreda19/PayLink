from datetime import timedelta
from decimal import Decimal
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.shared.clock import FakeClock
from app.shared.database import Base
from app.modules.payments.models import BillInquiry, IdempotencyKey, Payment, PaymentStateHistory
from app.modules.payments.schemas import InquiryRequest, PayBillRequest
from app.modules.payments.service import (
    BillerUnavailableError,
    IdempotencyConflictError,
    PaymentService,
)
from tests.payments.fakes import (
    FakeBillerPort,
    FakeCatalogPort,
    FakeFeePort,
    FakeFraudPort,
    FakeWalletPort,
)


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
    wallet.balances["wallet-1"] = Decimal("500.00")
    biller = FakeBillerPort()
    catalog = FakeCatalogPort()
    fee = FakeFeePort()
    fraud = FakeFraudPort()

    service = PaymentService(
        db=db_session,
        clock=clock,
        wallet_port=wallet,
        biller_port=biller,
        catalog_port=catalog,
        fee_port=fee,
        fraud_port=fraud,
    )
    return service, db_session, clock, wallet, biller, catalog, fee, fraud


def test_inquire_bill_success_and_disabled_biller(wiring):
    service, db, _, _, biller, catalog, _, _ = wiring
    biller.next_inquiry_amount = Decimal("120.00")

    res = service.inquire_bill(
        InquiryRequest(
            customer_id="cust-1",
            biller_id="biller-elec",
            service_id="srv-postpaid",
            input_fields={"account_number": "12345"},
        )
    )
    assert res.bill_amount == Decimal("120.00")
    assert res.fee_amount == Decimal("5.00")
    assert res.total_amount == Decimal("125.00")
    assert db.query(BillInquiry).count() == 1

    # Disabled biller rejected
    catalog.enabled = False
    with pytest.raises(BillerUnavailableError):
        service.inquire_bill(
            InquiryRequest(
                customer_id="cust-1",
                biller_id="biller-elec",
                service_id="srv-postpaid",
                input_fields={"account_number": "12345"},
            )
        )


def test_pay_bill_happy_path_and_history(wiring):
    service, db, _, wallet, biller, _, _, _ = wiring
    biller.next_inquiry_amount = Decimal("100.00")
    biller.next_pay_outcome = "CONFIRMED"

    inq = service.inquire_bill(
        InquiryRequest(
            customer_id="cust-1",
            biller_id="biller-elec",
            service_id="srv-postpaid",
            input_fields={"account_number": "12345"},
        )
    )

    payment = service.pay_bill(
        idempotency_key="idem-happy-1",
        req=PayBillRequest(
            inquiry_id=inq.inquiry_id,
            customer_id="cust-1",
            wallet_id="wallet-1",
            amount=Decimal("105.00"),
        ),
    )

    assert payment.status == "Completed"
    assert payment.biller_ref == "BILLER-REF-001"
    # 500.00 - 105.00 = 395.00 available, 0 held after commit
    assert wallet.balances["wallet-1"] == Decimal("395.00")
    assert wallet.held["wallet-1"] == Decimal("0.00")

    history = db.query(PaymentStateHistory).all()
    assert [h.to_state for h in history] == ["FundsHeld", "SentToBiller", "Completed"]


def test_pay_bill_refusal_triggers_auto_refund(wiring):
    service, db, _, wallet, biller, _, _, _ = wiring
    biller.next_inquiry_amount = Decimal("100.00")
    biller.next_pay_outcome = "REFUSED"

    inq = service.inquire_bill(
        InquiryRequest(
            customer_id="cust-1",
            biller_id="biller-elec",
            service_id="srv-postpaid",
            input_fields={"account_number": "12345"},
        )
    )

    payment = service.pay_bill(
        idempotency_key="idem-refuse-1",
        req=PayBillRequest(
            inquiry_id=inq.inquiry_id,
            customer_id="cust-1",
            wallet_id="wallet-1",
            amount=Decimal("105.00"),
        ),
    )

    assert payment.status == "Refunded"
    # Funds released back to wallet
    assert wallet.balances["wallet-1"] == Decimal("500.00")
    assert wallet.held["wallet-1"] == Decimal("0.00")

    history = db.query(PaymentStateHistory).all()
    assert [h.to_state for h in history] == ["FundsHeld", "SentToBiller", "Failed", "Refunded"]


def test_pay_bill_fraud_block_rejects_without_holding_funds(wiring):
    service, _, _, wallet, biller, _, _, fraud = wiring
    biller.next_inquiry_amount = Decimal("100.00")
    fraud.allow = False

    inq = service.inquire_bill(
        InquiryRequest(
            customer_id="cust-1",
            biller_id="biller-elec",
            service_id="srv-postpaid",
            input_fields={"account_number": "12345"},
        )
    )

    payment = service.pay_bill(
        idempotency_key="idem-fraud-1",
        req=PayBillRequest(
            inquiry_id=inq.inquiry_id,
            customer_id="cust-1",
            wallet_id="wallet-1",
            amount=Decimal("105.00"),
        ),
    )

    assert payment.status == "Rejected"
    assert wallet.balances["wallet-1"] == Decimal("500.00")
    assert len(biller.pay_calls) == 0


def test_idempotency_replay_conflict_and_expiry(wiring):
    service, _, clock, wallet, biller, _, _, _ = wiring
    biller.next_inquiry_amount = Decimal("100.00")
    biller.next_pay_outcome = "CONFIRMED"

    inq = service.inquire_bill(
        InquiryRequest(
            customer_id="cust-1",
            biller_id="biller-elec",
            service_id="srv-postpaid",
            input_fields={"account_number": "12345"},
        )
    )

    req = PayBillRequest(
        inquiry_id=inq.inquiry_id,
        customer_id="cust-1",
        wallet_id="wallet-1",
        amount=Decimal("105.00"),
    )

    first = service.pay_bill(idempotency_key="idem-replay-1", req=req)
    second = service.pay_bill(idempotency_key="idem-replay-1", req=req)

    # Same reference returned, charged only once
    assert first.reference == second.reference
    assert wallet.balances["wallet-1"] == Decimal("395.00")
    assert len(biller.pay_calls) == 1

    # Different payload with same key -> 409 Conflict
    different_req = PayBillRequest(
        inquiry_id=inq.inquiry_id,
        customer_id="cust-1",
        wallet_id="wallet-1",
        amount=Decimal("200.00"),
    )
    with pytest.raises(IdempotencyConflictError):
        service.pay_bill(idempotency_key="idem-replay-1", req=different_req)

    # After 24h expiry, key can be reused for a new payment
    clock.advance(hours=25)
    third = service.pay_bill(idempotency_key="idem-replay-1", req=req)
    assert third.reference != first.reference
    assert len(biller.pay_calls) == 2
