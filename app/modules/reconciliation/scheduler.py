import logging

from app.modules.reconciliation.events import (
    ReconciliationCompleted,
    reconciliation_completion_id,
)
from app.modules.reconciliation.locking import settlement_file_lock
from app.modules.reconciliation.publisher import ReconciliationPublisher
from app.modules.reconciliation.report import ReconciliationReportService
from app.modules.reconciliation.repository import ReconciliationRepository
from app.modules.reconciliation.storage import SettlementStorage
from app.modules.reconciliation.workflow import ReconciliationWorkflow
from app.shared.database import engine

logger = logging.getLogger(__name__)


class ReconciliationScheduler:

    def __init__(
        self,
        repository: ReconciliationRepository,
        storage: SettlementStorage | None = None,
        publisher: ReconciliationPublisher | None = None,
    ):
        self.repository = repository

        self.storage = (
            storage if storage is not None
            else SettlementStorage()
        )

        self.publisher = (
            publisher if publisher is not None
            else ReconciliationPublisher()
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
            if (
                not self.storage.is_processed(settlement_file.id)
                or not self.storage.is_event_published(settlement_file.id)
            )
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

                with settlement_file_lock(engine, file_id):
                    if self.storage.is_processed(file_id):

                        if self.storage.is_event_published(file_id):
                            continue

                        report = ReconciliationReportService(
                            self.repository
                        ).get_report(file_id)

                    else:

                        report = self.workflow.process_existing_file(
                            file_id
                        )

                    event = ReconciliationCompleted(
                        settlement_file_id=file_id,
                        total_payments=report["total_payments"],
                        matched=report["matched"],
                        discrepancies=report["discrepancies"],
                        event_id=reconciliation_completion_id(file_id),
                    )

                    self.publisher.publish_reconciliation_completed(
                        event
                    )

                    self.storage.mark_event_published(file_id)

                    summary["processed"] += 1

                    logger.info(
                        "Reconciliation completed and published for file %s",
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