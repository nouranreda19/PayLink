
import json
import os
from dataclasses import asdict
from typing import ClassVar

import pika
from dotenv import load_dotenv

from app.modules.notifications.domain.events import (
    PaymentCompleted,
    PaymentEvent,
    PaymentFailed,
    PaymentRejected,
)
from app.shared.ports.payment_event_publisher import (
    PaymentEventPublisher,
)

load_dotenv()


class RabbitMQPaymentEventPublisher(PaymentEventPublisher):
    """Publishes payment outcome events to RabbitMQ."""

    EXCHANGE = "payment.events"

    ROUTING_KEYS: ClassVar[dict[type, str]] = {
        PaymentCompleted: "payment.completed",
        PaymentFailed: "payment.failed",
        PaymentRejected: "payment.rejected",
    }

    def publish(self, event: PaymentEvent) -> None:
        """Serialize and publish an event with broker confirmation."""

        event_type = type(event)

        if event_type not in self.ROUTING_KEYS:
            raise ValueError(
                f"Unsupported payment event: {event_type.__name__}"
            )

        username = os.getenv("RABBITMQ_USER")
        password = os.getenv("RABBITMQ_PASSWORD")

        if not username or not password:
            raise RuntimeError(
                "RabbitMQ credentials are not configured."
            )

        payload = {
            "event_type": event_type.__name__,
            **asdict(event),
        }

        body = json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")

        credentials = pika.PlainCredentials(
            username,
            password,
        )

        parameters = pika.ConnectionParameters(
            host=os.getenv("RABBITMQ_HOST", "localhost"),
            port=int(os.getenv("RABBITMQ_PORT", "5672")),
            virtual_host=os.getenv("RABBITMQ_VHOST", "/"),
            credentials=credentials,
            heartbeat=30,
            blocked_connection_timeout=10,
            connection_attempts=3,
            retry_delay=1,
        )

        connection = pika.BlockingConnection(parameters)

        try:
            channel = connection.channel()
            channel.confirm_delivery()

            channel.basic_publish(
                exchange=self.EXCHANGE,
                routing_key=self.ROUTING_KEYS[event_type],
                body=body,
                properties=pika.BasicProperties(
                    content_type="application/json",
                    content_encoding="utf-8",
                    delivery_mode=2,
                    type=event_type.__name__,
                ),
                mandatory=True,
            )
        finally:
            if connection.is_open:
                connection.close()
