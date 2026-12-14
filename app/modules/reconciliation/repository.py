from sqlalchemy.orm import Session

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