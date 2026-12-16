from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.modules.payments.models import Payment
from app.modules.payments.state_machine import PaymentStatus
from app.modules.reconciliation.models import (
    ReconciliationItem,
    SettlementFile,
)


class ReconciliationRepository:

    def __init__(self, db: Session):
        self.db = db

    def save_report(
        self,
        settlement_file: SettlementFile,
        items: list[ReconciliationItem],
    ) -> None:
        try:
            self.db.add(settlement_file)
            self.db.flush()

            for item in items:
                item.settlement_file_id = settlement_file.id

            self.db.add_all(items)
            self.db.commit()

        except Exception:
            self.db.rollback()
            raise

    def get_settlement_file(
        self,
        file_id: str,
    ) -> SettlementFile | None:
        return self.db.get(SettlementFile, file_id)

    def get_report(
        self,
        file_id: str,
    ) -> list[ReconciliationItem]:
        return (
            self.db.query(ReconciliationItem)
            .filter(
                ReconciliationItem.settlement_file_id == file_id
            )
            .order_by(ReconciliationItem.payment_reference)
            .all()
        )

    def get_settlement_files(self) -> list[SettlementFile]:
        return (
            self.db.query(SettlementFile)
            .order_by(
                SettlementFile.settlement_date,
                SettlementFile.uploaded_at,
            )
            .all()
        )

    def get_payments_for_settlement(
        self,
        settlement_file: SettlementFile,
        references: list[str],
    ) -> list[Payment]:

        cairo = ZoneInfo("Africa/Cairo")

        start = datetime.combine(
            settlement_file.settlement_date,
            time.min,
            tzinfo=cairo,
        )

        end = start + timedelta(days=1)

        payments = (
            self.db.query(Payment)
            .filter(
                Payment.biller_id == settlement_file.biller_id,
                Payment.created_at >= start.astimezone(UTC),
                Payment.created_at < end.astimezone(UTC),
                or_(
                    Payment.state.in_([
                        PaymentStatus.COMPLETED.value,
                        PaymentStatus.UNKNOWN.value,
                    ]),
                    # Keep settlement-refunded payments visible on report retries.
                    and_(
                        Payment.state == PaymentStatus.REFUNDED.value,
                        Payment.failure_reason
                        == "Failure confirmed via settlement reconciliation",
                    ),
                ),
            )
            .all()
        )

        payments_by_id = {
            payment.id: payment
            for payment in payments
        }

        batch_size = 500

        for index in range(0, len(references), batch_size):
            batch = references[index:index + batch_size]

            referenced_payments = (
                self.db.query(Payment)
                .filter(
                    Payment.biller_id == settlement_file.biller_id,
                    Payment.reference.in_(batch),
                )
                .all()
            )

            for payment in referenced_payments:
                payments_by_id[payment.id] = payment

        return list(payments_by_id.values())

    def replace_report(
        self,
        file_id: str,
        items: list[ReconciliationItem],
    ) -> None:
        try:
            for old_item in self.get_report(file_id):
                self.db.delete(old_item)

            self.db.flush()

            for item in items:
                item.settlement_file_id = file_id

            self.db.add_all(items)
            self.db.commit()

        except Exception:
            self.db.rollback()
            raise