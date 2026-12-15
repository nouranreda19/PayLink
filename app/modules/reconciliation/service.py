from app.modules.payments.models import Payment
from app.modules.payments.state_machine import PaymentStatus
from app.modules.reconciliation.models import ReconciliationItem
from app.modules.reconciliation.parser import SettlementRecord


def normalize_status(status: str) -> str:
    status = status.strip().upper()

    if status in {"COMPLETED", "CONFIRMED"}:
        return PaymentStatus.COMPLETED.value

    if status in {"FAILED", "REFUSED"}:
        return PaymentStatus.FAILED.value

    return status


def match_payments(
    settlement_file_id: str,
    records: list[SettlementRecord],
    payments: list[Payment],
) -> list[ReconciliationItem]:

    results = []

    payments_by_reference = {
        payment.reference: payment
        for payment in payments
    }

    matched_references = set()

    for record in records:

        if record.payment_reference in matched_references:
            raise ValueError(
                f"Duplicate payment reference: {record.payment_reference}"
            )

        matched_references.add(record.payment_reference)

        payment = payments_by_reference.get(
            record.payment_reference
        )

        file_status = normalize_status(record.status)

        if payment is None:
            resolution_status = "MISSING_IN_PAYLINK"
            notes = "Payment exists in settlement file but not in PayLink"

        elif (
            payment.state in {
                PaymentStatus.FAILED.value,
                PaymentStatus.REFUNDED.value,
            }
            and file_status == PaymentStatus.COMPLETED.value
        ):
            resolution_status = "SUPPORT_REVIEW"
            notes = (
                "Failed or refunded payment reported as completed "
                "by biller. Manual review required."
            )

        elif payment.bill_amount != record.amount:
            resolution_status = "AMOUNT_MISMATCH"
            notes = (
                f"Settlement amount: {record.amount}, "
                f"PayLink amount: {payment.bill_amount}"
            )

        elif (
            payment.state == PaymentStatus.UNKNOWN.value
            and file_status == PaymentStatus.COMPLETED.value
        ):
            resolution_status = "RESOLVE_COMPLETED"
            notes = "Unknown payment confirmed by settlement file"

        elif (
            payment.state == PaymentStatus.COMPLETED.value
            and file_status == PaymentStatus.COMPLETED.value
        ) or (
            payment.state in {
                PaymentStatus.FAILED.value,
                PaymentStatus.REFUNDED.value,
            }
            and file_status == PaymentStatus.FAILED.value
        ):
            resolution_status = "MATCHED"
            notes = None

        else:
            resolution_status = "STATUS_MISMATCH"
            notes = (
                f"Settlement status: {record.status}, "
                f"PayLink state: {payment.state}"
            )

        item = ReconciliationItem(
            settlement_file_id=settlement_file_id,
            payment_id=payment.id if payment else None,
            payment_reference=record.payment_reference,
            file_amount=record.amount,
            file_status=record.status,
            paylink_state=payment.state if payment else None,
            resolution_status=resolution_status,
            notes=notes,
        )

        results.append(item)

    for payment in payments:

        if payment.reference not in matched_references:

            if payment.state == PaymentStatus.UNKNOWN.value:
                resolution_status = "RESOLVE_FAILED"
                notes = "Unknown payment missing from settlement file"

            else:
                resolution_status = "MISSING_IN_FILE"
                notes = (
                    "Payment exists in PayLink "
                    "but not in settlement file"
                )

            item = ReconciliationItem(
                settlement_file_id=settlement_file_id,
                payment_id=payment.id,
                payment_reference=payment.reference,
                file_amount=None,
                file_status=None,
                paylink_state=payment.state,
                resolution_status=resolution_status,
                notes=notes,
            )

            results.append(item)

    return results