from collections import Counter

from app.modules.reconciliation.repository import ReconciliationRepository


class ReconciliationReportService:

    def __init__(self, repository: ReconciliationRepository):
        self.repository = repository

    def get_report(self, file_id: str) -> dict:

        settlement_file = self.repository.get_settlement_file(file_id)

        if settlement_file is None:
            raise ValueError("Settlement file not found")

        items = self.repository.get_report(file_id)

        counts = Counter(
            item.resolution_status for item in items
        )

        matched = counts.get("MATCHED", 0)

        return {
            "settlement_file_id": settlement_file.id,
            "biller_id": settlement_file.biller_id,
            "settlement_date": settlement_file.settlement_date,
            "file_name": settlement_file.file_name,
            "total_payments": len(items),
            "matched": matched,
            "discrepancies": len(items) - matched,
            "status_counts": dict(counts),
            "items": items,
        }