import json
import logging
import os
from uuid import UUID

import pika

from app.modules.reconciliation.events import (
    ReconciliationCompleted,
    reconciliation_completion_id,
)
from app.modules.reconciliation.publisher import ReconciliationPublisher
from app.modules.reconciliation.report import ReconciliationReportService
from app.modules.reconciliation.repository import ReconciliationRepository
from app.modules.reconciliation.storage import SettlementStorage
from app.modules.reconciliation.workflow import ReconciliationWorkflow
from app.shared.database import SessionLocal

logger = logging.getLogger(__name__)


class InvalidEventError(ValueError):
    pass


class ReconciliationConsumer:

    def __init__(
        self,
        publisher: ReconciliationPublisher | None = None,
    ) -> None:
        self.publisher = (
            publisher
            if publisher is not None
            else ReconciliationPublisher()
        )

        self.queue = os.getenv(
            "RECONCILIATION_QUEUE",
            "reconciliation.settlement.queue",
        )

    def validate_event(self, payload: dict) -> str:

        if payload.get("event_type") != "SettlementFileReceived":
            raise InvalidEventError("Unsupported event type")

        file_id = payload.get("settlement_file_id")

        if not isinstance(file_id, str):
            raise InvalidEventError("Invalid settlement file ID")

        try:
            return str(UUID(file_id))

        except ValueError as exc:
            raise InvalidEventError(
                "Invalid settlement file ID"
            ) from exc

    def process_event(self, payload: dict) -> None:

        file_id = self.validate_event(payload)
        storage = SettlementStorage()

        is_processed = storage.is_processed(file_id)

        if is_processed and storage.is_event_published(file_id):

            logger.info(
                "Reconciliation already completed and published for file %s",
                file_id,
            )

            return

        with SessionLocal() as db:

            repository = ReconciliationRepository(db)

            if is_processed:

                report = ReconciliationReportService(
                    repository
                ).get_report(file_id)

            else:

                workflow = ReconciliationWorkflow(
                    repository,
                    storage,
                )

                report = workflow.process_existing_file(file_id)

            event = ReconciliationCompleted(
                settlement_file_id=file_id,
                total_payments=report["total_payments"],
                matched=report["matched"],
                discrepancies=report["discrepancies"],
                event_id=reconciliation_completion_id(file_id),
            )

        self.publisher.publish_reconciliation_completed(event)

        storage.mark_event_published(file_id)

        logger.info(
            "Reconciliation completed for file %s",
            file_id,
        )

    def on_message(
        self,
        channel,
        method,
        properties,
        body,
    ) -> None:

        try:
            payload = json.loads(body)

            if not isinstance(payload, dict):
                raise InvalidEventError("Invalid event payload")

        except (
            json.JSONDecodeError,
            UnicodeDecodeError,
            InvalidEventError,
        ):

            logger.exception("Invalid reconciliation payload")

            channel.basic_nack(
                delivery_tag=method.delivery_tag,
                requeue=False,
            )

            return

        try:
            self.process_event(payload)

        except InvalidEventError:

            logger.exception("Invalid reconciliation event")

            channel.basic_nack(
                delivery_tag=method.delivery_tag,
                requeue=False,
            )

        except Exception:

            logger.exception(
                "Failed to process reconciliation event"
            )

            channel.basic_nack(
                delivery_tag=method.delivery_tag,
                requeue=not method.redelivered,
            )

        else:

            channel.basic_ack(
                delivery_tag=method.delivery_tag,
            )

    def start(self) -> None:

        parameters = pika.URLParameters(
            self.publisher.amqp_url
        )

        parameters.heartbeat = 60
        parameters.blocked_connection_timeout = 30

        connection = pika.BlockingConnection(parameters)

        try:

            channel = connection.channel()

            channel.queue_declare(
                queue=self.queue,
                passive=True,
            )

            channel.basic_qos(prefetch_count=1)

            channel.basic_consume(
                queue=self.queue,
                on_message_callback=self.on_message,
                auto_ack=False,
            )

            logger.info(
                "Listening on queue %s",
                self.queue,
            )

            channel.start_consuming()

        except KeyboardInterrupt:

            logger.info("Reconciliation consumer stopped")

        finally:

            if connection.is_open:
                connection.close()


def main() -> None:

    from app.main import app  # noqa: F401

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    ReconciliationConsumer().start()


if __name__ == "__main__":
    main()