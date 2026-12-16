from datetime import date, datetime
from uuid import uuid4

from app.modules.payments.commands import ResolveSettlementPaymentCommand
from app.modules.payments.factory import create_payment_service
from app.modules.payments.models import Payment
from app.modules.reconciliation.models import SettlementFile
from app.modules.reconciliation.parser import parse_settlement_csv
from app.modules.reconciliation.report import ReconciliationReportService
from app.modules.reconciliation.repository import ReconciliationRepository
from app.modules.reconciliation.service import match_payments
from app.modules.reconciliation.storage import SettlementStorage


class SettlementFileNotFoundError(Exception):
    pass


class ReconciliationWorkflow:

    def __init__(
        self,
        repository: ReconciliationRepository,
        storage: SettlementStorage | None = None,
    ):
        self.repository = repository
        self.storage = (
            storage if storage is not None
            else SettlementStorage()
        )

    def run(
        self,
        biller_id: str,
        settlement_date: date,
        file_name: str,
        content: str,
        payments: list[Payment],
        uploaded_at: datetime,
    ) -> SettlementFile:

        records = parse_settlement_csv(content)

        if any(payment.biller_id != biller_id for payment in payments):
            raise ValueError(
                "Payments must belong to the selected biller"
            )

        settlement_file = SettlementFile(
            id=str(uuid4()),
            biller_id=biller_id,
            settlement_date=settlement_date,
            file_name=file_name,
            uploaded_at=uploaded_at,
        )

        items = match_payments(
            settlement_file.id,
            records,
            payments,
        )

        self.repository.save_report(
            settlement_file,
            items,
        )

        return settlement_file

    def process_existing_file(
        self,
        file_id: str,
    ) -> dict:

        settlement_file = self.repository.get_settlement_file(
            file_id
        )

        if settlement_file is None:
            raise SettlementFileNotFoundError(
                "Settlement file not found"
            )

        content = self.storage.read(file_id)

        records = parse_settlement_csv(content)

        references = [
            record.payment_reference
            for record in records
        ]

        if len(set(references)) != len(references):
            raise ValueError("Duplicate payment references")

        payments = self.repository.get_payments_for_settlement(
            settlement_file,
            references,
        )

        items = match_payments(
            file_id,
            records,
            payments,
        )

        resolutions = [
            (item.payment_reference, item.resolution_status == "RESOLVE_COMPLETED")
            for item in items
            if item.resolution_status in {"RESOLVE_COMPLETED", "RESOLVE_FAILED"}
        ]

        if resolutions:
            payment_service = create_payment_service(self.repository.db)

            for reference, confirmed in resolutions:
                ResolveSettlementPaymentCommand(
                    service=payment_service,
                    payment_ref=reference,
                    confirmed=confirmed,
                ).execute()

            # Re-read committed payment states before producing the report.
            self.repository.db.expire_all()
            payments = self.repository.get_payments_for_settlement(
                settlement_file,
                references,
            )
            items = match_payments(file_id, records, payments)

        self.repository.replace_report(
            file_id,
            items,
        )

        self.storage.mark_processed(file_id)

        report_service = ReconciliationReportService(
            self.repository
        )

        return report_service.get_report(file_id)
