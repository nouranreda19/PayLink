import json
import logging
import os
from typing import Any

import pika

from app.shared.ports.event_publisher_port import PaymentEventPublisherPort

logger = logging.getLogger(__name__)


class RabbitMQEventPublisher(PaymentEventPublisherPort):
    """Publishes payment events to the `payment.events` topic exchange via RabbitMQ."""

    EXCHANGE_NAME = "payment.events"

    def __init__(
        self,
        amqp_url: str | None = None,
        fallback_to_noop: bool = True,
    ) -> None:
        self.amqp_url = amqp_url or os.getenv(
            "RABBITMQ_URL", "amqp://guest:guest@localhost:5672/%2F"
        )
        self.fallback_to_noop = fallback_to_noop
        self.published_log: list[tuple[str, dict[str, Any]]] = []

    def publish(self, routing_key: str, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, default=str).encode("utf-8")
        try:
            params = pika.URLParameters(self.amqp_url)
            params.socket_timeout = 2
            connection = pika.BlockingConnection(params)
            try:
                channel = connection.channel()
                channel.exchange_declare(
                    exchange=self.EXCHANGE_NAME,
                    exchange_type="topic",
                    durable=True,
                )
                channel.basic_publish(
                    exchange=self.EXCHANGE_NAME,
                    routing_key=routing_key,
                    body=body,
                    properties=pika.BasicProperties(
                        content_type="application/json",
                        delivery_mode=2,  # persistent
                    ),
                )
            finally:
                connection.close()
            self.published_log.append((routing_key, payload))
        except Exception as exc:
            if not self.fallback_to_noop:
                raise
            logger.warning(
                "RabbitMQ unavailable (%s); recorded event %s locally.",
                exc,
                routing_key,
            )
            self.published_log.append((routing_key, payload))
