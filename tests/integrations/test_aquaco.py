from decimal import Decimal

import httpx

from app.integrations.billers.aquaco import AquaCoAdapter
from app.shared.ports.biller_port import BillerPayStatus


def test_inquire_returns_bill_amount(monkeypatch):
    # Create the adapter we want to test.
    adapter = AquaCoAdapter()

    # Pretend AquaCo replied with this SOAP response.
    def fake_send(operation, fields):
        assert operation == "InquireBill"
        return {
            "billAmount": "250.00",
            "status": "FOUND",
        }

    # Replace the real network request with our fake response.
    monkeypatch.setattr(adapter, "_send_soap", fake_send)

    # Ask the adapter to inquire about a customer's bill.
    result = adapter.inquire(
        "AQUA_CO",
        "ELECTRICITY",
        {"account_number": "ACC-001"},
    )

    # Check that the amount was converted into Decimal.
    assert result.bill_amount == Decimal("250.00")


def test_pay_returns_confirmed(monkeypatch):
    adapter = AquaCoAdapter()

    # Simulate a successful AquaCo payment response.
    def fake_send(operation, fields):
        assert operation == "PayBill"
        return {
            "status": "CONFIRMED",
            "confirmationReference": "AQUA-PAY-001",
        }

    monkeypatch.setattr(adapter, "_send_soap", fake_send)

    result = adapter.pay(
        "AQUA_CO",
        "ELECTRICITY",
        "PAY-001",
        Decimal("250.00"),
        {"account_number": "ACC-001"},
    )

    # Check the standard result returned to PayLink.
    assert result.status == BillerPayStatus.CONFIRMED
    assert result.biller_ref == "AQUA-PAY-001"


def test_query_status_returns_confirmed(monkeypatch):
    adapter = AquaCoAdapter()

    # Simulate AquaCo confirming the payment status.
    def fake_send(operation, fields):
        assert operation == "QueryPaymentStatus"
        return {
            "status": "CONFIRMED",
            "confirmationReference": "AQUA-PAY-001",
        }

    monkeypatch.setattr(adapter, "_send_soap", fake_send)

    result = adapter.query_status("AQUA_CO", "PAY-001")

    assert result.status == BillerPayStatus.CONFIRMED
    assert result.biller_ref == "AQUA-PAY-001"

def test_pay_returns_refused_for_business_error(monkeypatch):
    adapter = AquaCoAdapter()

    # Simulate AquaCo returning a SOAP Fault for an invalid account.
    def fake_send(operation, fields):
        return {
            "soap_fault": {
                "error_code": "INVALID_ACCOUNT",
                "message": "The account number is invalid",
            }
        }

    monkeypatch.setattr(adapter, "_send_soap", fake_send)

    result = adapter.pay(
        "AQUA_CO",
        "ELECTRICITY",
        "PAY-002",
        Decimal("250.00"),
        {"account_number": "INVALID-001"},
    )

    assert result.status == BillerPayStatus.REFUSED


def test_pay_returns_timeout_when_aquaco_does_not_respond(monkeypatch):
    adapter = AquaCoAdapter()

    # Simulate a network timeout while contacting AquaCo.
    def fake_send(operation, fields):
        raise httpx.TimeoutException("AquaCo did not respond in time")

    monkeypatch.setattr(adapter, "_send_soap", fake_send)

    result = adapter.pay(
        "AQUA_CO",
        "ELECTRICITY",
        "PAY-003",
        Decimal("250.00"),
        {"account_number": "ACC-001"},
    )

    assert result.status == BillerPayStatus.TIMEOUT

def test_query_unknown_payment_returns_timeout(monkeypatch):
    adapter = AquaCoAdapter()

    # AquaCo has no record of this payment.
    def fake_send(operation, fields):
        return {
            "status": "REFUSED",
            "errorCode": "PAYMENT_NOT_FOUND",
        }

    monkeypatch.setattr(adapter, "_send_soap", fake_send)

    result = adapter.query_status("AQUA_CO", "PAY-999")

    # No record does not prove that the payment failed.
    assert result.status == BillerPayStatus.TIMEOUT

def test_pay_returns_refused_when_amount_exceeds_bill(monkeypatch):
    adapter = AquaCoAdapter()

    # Simulate AquaCo rejecting a payment above the bill amount.
    def fake_send(operation, fields):
        assert operation == "PayBill"
        assert fields["amount"] == "300.00"

        return {
            "soap_fault": {
                "error_code": "AMOUNT_EXCEEDS_BILL",
                "message": "Payment amount cannot exceed the outstanding bill",
            }
        }

    monkeypatch.setattr(adapter, "_send_soap", fake_send)

    result = adapter.pay(
        "AQUA_CO",
        "WATER",
        "PAY-OVER-001",
        Decimal("300.00"),
        {"account_number": "ACC-001"},
    )

    # AquaCo's business rejection must become REFUSED.
    assert result.status == BillerPayStatus.REFUSED
    assert "AMOUNT_EXCEEDS_BILL" in result.reason


