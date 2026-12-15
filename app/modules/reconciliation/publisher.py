import json
import os

import pika

from app.modules.reconciliation.events import (
    ReconciliationCompleted,
    SettlementFileReceived,
)


class ReconciliationPublisher:

    EXCHANGE = "payment.events"

    def _get_connection(self):
        credentials = pika.PlainCredentials(
            os.environ["RABBITMQ_USER"],
            os.environ["RABBITMQ_PASSWORD"],
        )

        parameters = pika.ConnectionParameters(
            host=os.getenv("RABBITMQ_HOST", "localhost"),
            port=int(os.getenv("RABBITMQ_PORT", "5672")),
            virtual_host="/",
            credentials=credentials,
            heartbeat=60,
            blocked_connection_timeout=30,
            connection_attempts=3,
            retry_delay=2,
        )

        return pika.BlockingConnection(parameters)

    def _publish(
        self,
        routing_key: str,
        payload: dict,
        mandatory: bool = True,
    ) -> None:

        connection = self._get_connection()

        try:
            channel = connection.channel()

            channel.exchange_declare(
                exchange=self.EXCHANGE,
                exchange_type="topic",
                durable=True,
            )

            channel.confirm_delivery()

            channel.basic_publish(
                exchange=self.EXCHANGE,
                routing_key=routing_key,
                body=json.dumps(payload).encode("utf-8"),
                properties=pika.BasicProperties(
                    content_type="application/json",
                    delivery_mode=2,
                    message_id=payload["event_id"],
                    type=payload["event_type"],
                ),
                mandatory=mandatory,
            )

        finally:
            if connection.is_open:
                connection.close()

    def publish_settlement_received(
        self,
        event: SettlementFileReceived,
    ) -> None:

        self._publish(
            routing_key="settlement.file.received",
            payload=event.to_dict(),
        )

    def publish_reconciliation_completed(
        self,
        event: ReconciliationCompleted,
    ) -> None:

        self._publish(
            routing_key="reconciliation.completed",
            payload=event.to_dict(),
            mandatory=False,
        )