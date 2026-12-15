from decimal import Decimal
from uuid import UUID

from app.modules.payments.commands import HandleBillerCallbackCommand
from app.modules.payments.schemas import InquiryRequest, PayBillRequest
from app.shared.ports.biller_port import BillerPayStatus
from tests.payments.test_payment_service import (
    AGENT_ID,
    AGENT_WALLET_ID,
    BILLER_ID,
    CUST_ID,
    SERVICE_ID,
    db_session,  # noqa: F401
    wiring,  # noqa: F401
)


def create_agent_payment(test_wiring, status, key):
    service, _, _, _, biller, _, _, _, _, _ = test_wiring

    biller.next_inquiry_amount = Decimal("100.00")
    biller.next_pay_status = status

    inquiry = service.inquire_bill(
        InquiryRequest(
            customer_id=CUST_ID,
            biller_id=BILLER_ID,
            service_id=SERVICE_ID,
            input_fields={"account_number": "12345"},
        )
    )

    return service.pay_bill(
        idempotency_key=key,
        req=PayBillRequest(
            customer_id=CUST_ID,
            biller_id=inquiry.biller_id,
            service_id=inquiry.service_id,
            customer_inputs=inquiry.customer_inputs,
            bill_amount=inquiry.bill_amount,
            total_amount=inquiry.total_amount,
            agent_id=AGENT_ID,
        ),
    )


def test_no_commission_credit_on_refused_payment(wiring):  # noqa: F811
    _, _, _, wallet, _, _, _, _, _, _ = wiring

    payment = create_agent_payment(
        wiring,
        BillerPayStatus.REFUSED,
        "commission-refused",
    )

    assert payment.state == "Refunded"
    assert wallet.balances[UUID(AGENT_WALLET_ID)] == Decimal("0.00")


def test_no_commission_credit_before_completion(wiring):  # noqa: F811
    _, _, _, wallet, _, _, _, _, _, _ = wiring

    payment = create_agent_payment(
        wiring,
        BillerPayStatus.ACCEPTED,
        "commission-pending",
    )

    assert payment.state == "SentToBiller"
    assert wallet.balances[UUID(AGENT_WALLET_ID)] == Decimal("0.00")


def test_duplicate_callback_does_not_credit_commission_twice(wiring):  # noqa: F811
    service, _, _, wallet, _, _, _, _, _, _ = wiring

    payment = create_agent_payment(
        wiring,
        BillerPayStatus.ACCEPTED,
        "commission-callback",
    )

    assert wallet.balances[UUID(AGENT_WALLET_ID)] == Decimal("0.00")

    for _ in range(2):
        HandleBillerCallbackCommand(
            service=service,
            payment_ref=payment.reference,
            status=BillerPayStatus.CONFIRMED,
            external_ref="COMMISSION-CB-01",
            payload_json={"status": "CONFIRMED"},
        ).execute()

        assert wallet.balances[UUID(AGENT_WALLET_ID)] == Decimal("1.00")
