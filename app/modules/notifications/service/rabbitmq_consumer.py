
import json
import logging
import os
import threading

import pika
from dotenv import load_dotenv

# Register all application models on the shared SQLAlchemy metadata.
import app.modules.accounts_wallet.models
import app.modules.audit.models
import app.modules.biller_catalog.models
import app.modules.notifications.models
import app.modules.payments.models
import app.modules.reconciliation.models
import app.shared.config  # noqa: F401
from app.modules.notifications.domain.events import (
    PaymentCompleted,
    PaymentEvent,
    PaymentFailed,
    PaymentRejected,
)
from app.modules.notifications.service.mock_providers import (
    MockEmailProvider,
    MockPushProvider,
    MockSmsProvider,
)
from app.modules.notifications.service.notification_observer import (
    NotificationObserver,
)
from app.modules.notifications.service.notification_service import (
    NotificationService,
)
from app.modules.notifications.service.provider_config import (
    NotificationProviderConfig,
)
from app.shared.clock import SystemClock
from app.shared.database import SessionLocal

load_dotenv()

logger = logging.getLogger(__name__)

QUEUE_NAME = "notifications.queue"
RETRY_POLL_SECONDS = 15.0


def deserialize_event(payload: dict) -> PaymentEvent:
    """Rebuild a payment event from current or legacy publisher payloads."""

    raw_event_type = payload.get("event_type")
    event_id = payload.get("event_id")

    if not isinstance(event_id, str) or not event_id.strip():
        raise ValueError("Event is missing a valid event_id.")

    event_types = {
        "PaymentCompleted": "PaymentCompleted",
        "PaymentFailed": "PaymentFailed",
        "PaymentRejected": "PaymentRejected",
        # Backward compatibility for messages already queued before the
        # publisher and consumer contract was aligned.
        "payment.completed": "PaymentCompleted",
        "payment.failed": "PaymentFailed",
        "payment.rejected": "PaymentRejected",
    }
    event_type = event_types.get(raw_event_type)
    if event_type is None:
        raise ValueError(f"Unsupported event type: {raw_event_type}")

    payment_id = payload.get("payment_id")
    user_id = payload.get("user_id", payload.get("customer_id"))
    payment_reference = payload.get(
        "payment_reference",
        payload.get("payment_ref"),
    )

    if not payment_id or not user_id or not payment_reference:
        raise ValueError("Event is missing payment_id, user_id, or payment reference.")

    common = {
        "payment_id": str(payment_id),
        "user_id": str(user_id),
        "payment_reference": str(payment_reference),
        "event_id": event_id,
    }

    if event_type == "PaymentCompleted":
        return PaymentCompleted(**common)

    reason = payload.get("reason") or payload.get("failure_reason")
    if not isinstance(reason, str) or not reason.strip():
        reason = "Payment was not completed"

    if event_type == "PaymentRejected":
        funds_held = payload.get("funds_held", False)
        if not isinstance(funds_held, bool):
            raise ValueError("funds_held must be a boolean.")
        return PaymentRejected(
            **common,
            reason=reason,
            funds_held=funds_held,
        )

    funds_returned = payload.get("funds_returned")
    if funds_returned is None:
        # Older payment.failed messages did not include this field. A
        # rejected payment never reached the held-funds/refund stage.
        state = str(payload.get("state", "")).lower()
        if "reject" in state:
            return PaymentRejected(
                **common,
                reason=reason,
                funds_held=False,
            )
        funds_returned = True

    if not isinstance(funds_returned, bool):
        raise TypeError("funds_returned must be a boolean.")

    return PaymentFailed(
        **common,
        reason=reason,
        funds_returned=funds_returned,
    )



def create_notification_service(db) -> NotificationService:
    """Build the notification service for one database session."""

    config = NotificationProviderConfig(
        sms_should_fail=os.getenv("SMS_MOCK_SHOULD_FAIL", "false").strip().lower()
        in {"1", "true", "yes", "on"},
        push_should_fail=os.getenv("PUSH_MOCK_SHOULD_FAIL", "false").strip().lower()
        in {"1", "true", "yes", "on"},
        email_should_fail=os.getenv("EMAIL_MOCK_SHOULD_FAIL", "false").strip().lower()
        in {"1", "true", "yes", "on"},
    )

    return NotificationService(
        db=db,
        clock=SystemClock(),
        sms_provider=MockSmsProvider(config),
        push_provider=MockPushProvider(config),
        email_provider=MockEmailProvider(config),
    )


def create_observer(db) -> NotificationObserver:
    """Build the notification observer for one database session."""

    return NotificationObserver(
        create_notification_service(db)
    )


def process_message(channel, method, properties, body) -> None:
    """Process one RabbitMQ message and acknowledge it after success."""

    db = SessionLocal()

    try:
        payload = json.loads(body.decode("utf-8"))
        event = deserialize_event(payload)

        observer = create_observer(db)
        observer.handle(event)

        channel.basic_ack(delivery_tag=method.delivery_tag)

        logger.info(
            "Notification event processed: %s",
            event.event_id,
        )

    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        db.rollback()

        logger.exception("Invalid notification event; rejecting message.")

        channel.basic_nack(
            delivery_tag=method.delivery_tag,
            requeue=False,
        )

    except Exception:
        db.rollback()

        logger.exception("Notification processing failed.")

        channel.basic_nack(
            delivery_tag=method.delivery_tag,
            requeue=True,
        )

    finally:
        db.close()


def retry_notifications_once() -> int:
    """Run one retry cycle using an independent database session."""

    db = SessionLocal()

    try:
        service = create_notification_service(db)
        retried_count = service.retry_due_notifications()

        if retried_count:
            logger.info(
                "Notification retry cycle completed: %s notifications processed.",
                retried_count,
            )

        return retried_count

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


def run_retry_scheduler(
    stop_event: threading.Event,
    poll_interval: float = RETRY_POLL_SECONDS,
) -> None:
    """Periodically retry failed notifications without blocking RabbitMQ."""

    if poll_interval <= 0:
        raise ValueError("Retry scheduler interval must be positive.")

    logger.info(
        "Notification retry scheduler started. Poll interval: %s seconds.",
        poll_interval,
    )

    while not stop_event.is_set():
        try:
            retry_notifications_once()

        except Exception:
            logger.exception(
                "Notification retry scheduler cycle failed."
            )

        if stop_event.wait(poll_interval):
            break

    logger.info("Notification retry scheduler stopped.")


def main() -> None:
    """Connect to RabbitMQ and consume notification events."""

    username = os.getenv("RABBITMQ_USER")
    password = os.getenv("RABBITMQ_PASSWORD")

    if not username or not password:
        raise RuntimeError(
            "RabbitMQ credentials are not configured."
        )

    credentials = pika.PlainCredentials(username, password)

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

    retry_stop_event = threading.Event()
    retry_thread = None

    try:
        channel = connection.channel()

        channel.basic_qos(prefetch_count=1)

        channel.basic_consume(
            queue=QUEUE_NAME,
            on_message_callback=process_message,
            auto_ack=False,
        )

        retry_thread = threading.Thread(
            target=run_retry_scheduler,
            args=(retry_stop_event,),
            name="notification-retry-scheduler",
            daemon=True,
        )
        retry_thread.start()

        logger.info(
            "Waiting for messages on %s",
            QUEUE_NAME,
        )

        channel.start_consuming()

    finally:
        retry_stop_event.set()

        if retry_thread is not None:
            retry_thread.join(timeout=5)

        if connection.is_open:
            connection.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
