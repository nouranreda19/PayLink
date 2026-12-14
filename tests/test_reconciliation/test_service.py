from decimal import Decimal

from app.modules.payments.models import Payment
from app.modules.reconciliation.parser import SettlementRecord
from app.modules.reconciliation.service import match_payments


def create_payment(
    reference: str,
    amount: str,
    state: str = "Completed",
) -> Payment:
    return Payment(
        id=f"id-{reference}",
        reference=reference,
        bill_amount=Decimal(amount),
        state=state,
    )


def create_record(
    reference: str,
    amount: str,
    status: str = "Completed",
) -> SettlementRecord:
    return SettlementRecord(
        payment_reference=reference,
        amount=Decimal(amount),
        status=status,
    )


def test_matching_payment():
    payments = [create_payment("PAY-001", "100.00")]
    records = [create_record("PAY-001", "100.00")]

    results = match_payments("file-1", records, payments)

    assert len(results) == 1
    assert results[0].resolution_status == "MATCHED"
    assert results[0].payment_reference == "PAY-001"
    assert results[0].payment_id == "id-PAY-001"
    assert results[0].settlement_file_id == "file-1"


def test_amount_mismatch():
    payments = [create_payment("PAY-001", "100.00")]
    records = [create_record("PAY-001", "150.00")]

    results = match_payments("file-1", records, payments)

    assert len(results) == 1
    assert results[0].resolution_status == "AMOUNT_MISMATCH"
    assert results[0].file_amount == Decimal("150.00")


def test_payment_missing_in_paylink():
    payments = []
    records = [create_record("PAY-001", "100.00")]

    results = match_payments("file-1", records, payments)

    assert len(results) == 1
    assert results[0].resolution_status == "MISSING_IN_PAYLINK"
    assert results[0].payment_id is None


def test_payment_missing_in_file():
    payments = [create_payment("PAY-001", "100.00")]
    records = []

    results = match_payments("file-1", records, payments)

    assert len(results) == 1
    assert results[0].resolution_status == "MISSING_IN_FILE"
    assert results[0].file_amount is None


def test_multiple_payments():
    payments = [
        create_payment("PAY-001", "100.00"),
        create_payment("PAY-002", "200.00"),
        create_payment("PAY-003", "300.00"),
    ]

    records = [
        create_record("PAY-001", "100.00"),
        create_record("PAY-002", "250.00"),
        create_record("PAY-004", "400.00"),
    ]

    results = match_payments("file-1", records, payments)

    statuses = {
        item.payment_reference: item.resolution_status
        for item in results
    }

    assert len(results) == 4

    assert statuses["PAY-001"] == "MATCHED"
    assert statuses["PAY-002"] == "AMOUNT_MISMATCH"
    assert statuses["PAY-003"] == "MISSING_IN_FILE"
    assert statuses["PAY-004"] == "MISSING_IN_PAYLINK"


def test_empty_payments_and_records():
    results = match_payments("file-1", [], [])

    assert results == []

def test_status_mismatch():
    payments = [
        create_payment("PAY-001", "100.00", "Completed")
    ]

    records = [
        create_record("PAY-001", "100.00", "Failed")
    ]

    results = match_payments("file-1", records, payments)

    assert results[0].resolution_status == "STATUS_MISMATCH"


def test_failed_payment_found_in_settlement():
    payments = [
        create_payment("PAY-001", "100.00", "Failed")
    ]

    records = [
        create_record("PAY-001", "100.00", "Completed")
    ]

    results = match_payments("file-1", records, payments)

    assert results[0].resolution_status == "SUPPORT_REVIEW"
    assert payments[0].state == "Failed"


def test_refunded_payment_found_in_settlement():
    payments = [
        create_payment("PAY-001", "100.00", "Refunded")
    ]

    records = [
        create_record("PAY-001", "100.00", "Completed")
    ]

    results = match_payments("file-1", records, payments)

    assert results[0].resolution_status == "SUPPORT_REVIEW"
    assert payments[0].state == "Refunded"


def test_unknown_payment_found_in_settlement():
    payments = [
        create_payment("PAY-001", "100.00", "Unknown")
    ]

    records = [
        create_record("PAY-001", "100.00", "Completed")
    ]

    results = match_payments("file-1", records, payments)

    assert results[0].resolution_status == "RESOLVE_COMPLETED"
    assert payments[0].state == "Unknown"


def test_unknown_payment_missing_in_settlement():
    payments = [
        create_payment("PAY-001", "100.00", "Unknown")
    ]

    results = match_payments("file-1", [], payments)

    assert results[0].resolution_status == "RESOLVE_FAILED"
    assert payments[0].state == "Unknown"


def test_duplicate_payment_reference():
    import pytest

    records = [
        create_record("PAY-001", "100.00"),
        create_record("PAY-001", "100.00"),
    ]

    with pytest.raises(ValueError, match="Duplicate"):
        match_payments("file-1", records, [])


def test_confirmed_biller_status():
    payments = [
        create_payment("PAY-001", "100.00", "Completed")
    ]

    records = [
        create_record("PAY-001", "100.00", "CONFIRMED")
    ]

    results = match_payments("file-1", records, payments)

    assert results[0].resolution_status == "MATCHED"


def test_unknown_payment_with_amount_mismatch():
    payments = [
        create_payment("PAY-001", "100.00", "Unknown")
    ]

    records = [
        create_record("PAY-001", "150.00", "Completed")
    ]

    results = match_payments("file-1", records, payments)

    assert results[0].resolution_status == "AMOUNT_MISMATCH"
    assert payments[0].state == "Unknown"