import json
import logging
import os
from typing import Any

import pika

from app.shared.ports.event_publisher_port import PaymentEventPublisherPort

logger = logging.getLogger(__name__)


class RabbitMQEventPublisher(PaymentEventPublisherPort):
    """Publishes payment events to the preconfigured RabbitMQ exchange."""

    EXCHANGE_NAME = "payment.events"

    def __init__(
        self,
        amqp_url: str | None = None,
        fallback_to_noop: bool = True,
    ) -> None:
        # Keep explicit URL support for tests and local overrides. In Docker,
        # use the Compose service host and credentials from the environment.
        self.amqp_url = amqp_url or os.getenv("RABBITMQ_URL")
        self.fallback_to_noop = fallback_to_noop
        self.published_log: list[tuple[str, dict[str, Any]]] = []

    def _connection_parameters(self) -> pika.ConnectionParameters | pika.URLParameters:
        if self.amqp_url:
            parameters = pika.URLParameters(self.amqp_url)
            parameters.socket_timeout = 2
            parameters.blocked_connection_timeout = 10
            return parameters

        username = os.getenv("RABBITMQ_USER")
        password = os.getenv("RABBITMQ_PASSWORD")
        if not username or not password:
            raise RuntimeError("RabbitMQ credentials are not configured.")

        return pika.ConnectionParameters(
            host=os.getenv("RABBITMQ_HOST", "localhost"),
            port=int(os.getenv("RABBITMQ_PORT", "5672")),
            virtual_host=os.getenv("RABBITMQ_VHOST", "/"),
            credentials=pika.PlainCredentials(username, password),
            heartbeat=30,
            blocked_connection_timeout=10,
            connection_attempts=3,
            retry_delay=1,
            socket_timeout=2,
        )

    def publish(self, routing_key: str, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")

        try:
            connection = pika.BlockingConnection(self._connection_parameters())
            try:
                channel = connection.channel()
                # The exchange is provisioned by rabbitmq/definitions.json.
                # Do not declare it here: the application account has no
                # configure permission on the exchange.
                channel.confirm_delivery()
                channel.basic_publish(
                    exchange=self.EXCHANGE_NAME,
                    routing_key=routing_key,
                    body=body,
                    properties=pika.BasicProperties(
                        content_type="application/json",
                        content_encoding="utf-8",
                        delivery_mode=2,
                    ),
                    mandatory=True,
                )
            finally:
                if connection.is_open:
                    connection.close()

            self.published_log.append((routing_key, payload))

        except Exception as exc:
            if not self.fallback_to_noop:
                raise

            logger.warning(
                "RabbitMQ publish failed for %s; event retained only in this "
                "process memory (not delivered to consumers): %s",
                routing_key,
                exc,
            )
            self.published_log.append((routing_key, payload))
