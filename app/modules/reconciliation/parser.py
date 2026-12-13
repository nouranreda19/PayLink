import csv
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from io import StringIO


@dataclass
class SettlementRecord:
    payment_reference: str
    amount: Decimal
    status: str


def parse_settlement_csv(content: str) -> list[SettlementRecord]:
    reader = csv.DictReader(StringIO(content))

    required_columns = {"payment_reference", "amount", "status"}

    if not required_columns.issubset(reader.fieldnames or []):
        raise ValueError("Missing required CSV columns")

    records = []

    for row in reader:
        reference = (row.get("payment_reference") or "").strip()
        amount_text = (row.get("amount") or "").strip()
        status = (row.get("status") or "").strip()

        if not reference:
            raise ValueError("Payment reference is required")

        if not status:
            raise ValueError("Payment status is required")

        try:
            amount = Decimal(amount_text)
        except InvalidOperation as exc:
            raise ValueError("Invalid payment amount") from exc

        if not amount.is_finite() or amount <= 0:
            raise ValueError("Payment amount must be positive and finite")

        record = SettlementRecord(
            payment_reference=reference,
            amount=amount,
            status=status,
        )

        records.append(record)

    return records