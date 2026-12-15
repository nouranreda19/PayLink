import json
import os

import pika

from app.modules.reconciliation.events import (
    ReconciliationCompleted,
    SettlementFileReceived,
)


class ReconciliationPublisher:
    EXCHANGE = "payment.events"

    def __init__(self, amqp_url: str | None = None) -> None:
        self.amqp_url = amqp_url or os.getenv("RABBITMQ_URL")

    def _connection_parameters(self):
        if self.amqp_url:
            parameters = pika.URLParameters(self.amqp_url)
        else:
            username = os.getenv("RABBITMQ_USER")
            password = os.getenv("RABBITMQ_PASSWORD")

            if not username or not password:
                raise RuntimeError(
                    "RabbitMQ credentials are not configured."
                )

            parameters = pika.ConnectionParameters(
                host=os.getenv("RABBITMQ_HOST", "localhost"),
                port=int(os.getenv("RABBITMQ_PORT", "5672")),
                virtual_host=os.getenv("RABBITMQ_VHOST", "/"),
                credentials=pika.PlainCredentials(
                    username,
                    password,
                ),
            )

        parameters.heartbeat = 60
        parameters.blocked_connection_timeout = 30
        parameters.connection_attempts = 3
        parameters.retry_delay = 2
        parameters.socket_timeout = 5

        return parameters

    def _get_connection(self):
        return pika.BlockingConnection(
            self._connection_parameters()
        )

    def _publish(
        self,
        routing_key: str,
        payload: dict,
        mandatory: bool = True,
    ) -> None:
        connection = self._get_connection()

        try:
            channel = connection.channel()

            # Exchange is provisioned by RabbitMQ definitions.
            channel.confirm_delivery()

            channel.basic_publish(
                exchange=self.EXCHANGE,
                routing_key=routing_key,
                body=json.dumps(
                    payload,
                    ensure_ascii=False,
                ).encode("utf-8"),
                properties=pika.BasicProperties(
                    content_type="application/json",
                    content_encoding="utf-8",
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
        )