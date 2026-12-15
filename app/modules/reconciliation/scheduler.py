import logging

from app.modules.reconciliation.repository import (
    ReconciliationRepository,
)
from app.modules.reconciliation.storage import SettlementStorage
from app.modules.reconciliation.workflow import ReconciliationWorkflow

logger = logging.getLogger(__name__)


class ReconciliationScheduler:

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

        self.workflow = ReconciliationWorkflow(
            self.repository,
            self.storage,
        )

    def get_pending_file_ids(self) -> list[str]:

        settlement_files = self.repository.get_settlement_files()

        return [
            settlement_file.id
            for settlement_file in settlement_files
            if not self.storage.is_processed(settlement_file.id)
        ]

    def run_pending_files(self) -> dict[str, int]:

        pending_file_ids = self.get_pending_file_ids()

        summary = {
            "total": len(pending_file_ids),
            "processed": 0,
            "failed": 0,
        }

        for file_id in pending_file_ids:
            try:
                self.workflow.process_existing_file(file_id)

                summary["processed"] += 1

                logger.info(
                    "Reconciliation completed for file %s",
                    file_id,
                )

            except Exception:
                self.repository.db.rollback()

                summary["failed"] += 1

                logger.exception(
                    "Reconciliation failed for file %s",
                    file_id,
                )

        logger.info(
            "Reconciliation job finished: %s",
            summary,
        )

        return summary