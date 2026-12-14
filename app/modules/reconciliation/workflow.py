from datetime import date, datetime
from uuid import uuid4

from app.modules.payments.models import Payment
from app.modules.reconciliation.models import SettlementFile
from app.modules.reconciliation.parser import parse_settlement_csv
from app.modules.reconciliation.repository import ReconciliationRepository
from app.modules.reconciliation.service import match_payments


class ReconciliationWorkflow:

    def __init__(self, repository: ReconciliationRepository):
        self.repository = repository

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
            raise ValueError("Payments must belong to the selected biller")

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