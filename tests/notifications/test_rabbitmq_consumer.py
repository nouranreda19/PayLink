
from unittest.mock import Mock

import pytest

from app.modules.notifications.domain.events import (
    PaymentCompleted,
    PaymentFailed,
    PaymentRejected,
)
from app.modules.notifications.service import rabbitmq_consumer
from app.modules.notifications.service.rabbitmq_consumer import (
    deserialize_event,
    process_message,
)


def test_deserialize_payment_completed_preserves_event_id():
    payload = {
        "event_type": "PaymentCompleted",
        "payment_id": "payment-1",
        "user_id": "user-1",
        "payment_reference": "PAY-123",
        "event_id": "event-123",
    }

    event = deserialize_event(payload)

    assert isinstance(event, PaymentCompleted)
    assert event.event_id == "event-123"
    assert event.payment_id == "payment-1"


def test_deserialize_payment_failed_preserves_event_id():
    payload = {
        "event_type": "PaymentFailed",
        "payment_id": "payment-2",
        "user_id": "user-1",
        "payment_reference": "PAY-456",
        "reason": "Biller unavailable",
        "funds_returned": True,
        "event_id": "event-456",
    }

    event = deserialize_event(payload)

    assert isinstance(event, PaymentFailed)
    assert event.event_id == "event-456"
    assert event.funds_returned is True


def test_deserialize_payment_rejected_preserves_event_id():
    payload = {
        "event_type": "PaymentRejected",
        "payment_id": "payment-3",
        "user_id": "user-1",
        "payment_reference": "PAY-789",
        "reason": "Insufficient funds",
        "funds_held": False,
        "event_id": "event-789",
    }

    event = deserialize_event(payload)

    assert isinstance(event, PaymentRejected)
    assert event.event_id == "event-789"
    assert event.funds_held is False


def test_deserialize_rejects_missing_event_id():
    payload = {
        "event_type": "PaymentCompleted",
        "payment_id": "payment-1",
        "user_id": "user-1",
        "payment_reference": "PAY-123",
    }

    with pytest.raises(ValueError, match="event_id"):
        deserialize_event(payload)


def test_deserialize_rejects_unknown_event_type():
    payload = {
        "event_type": "UnknownEvent",
        "event_id": "event-123",
    }

    with pytest.raises(ValueError, match="Unsupported event type"):
        deserialize_event(payload)


def test_process_message_acknowledges_successful_event(monkeypatch):
    db = Mock()
    observer = Mock()

    monkeypatch.setattr(
        rabbitmq_consumer,
        "SessionLocal",
        lambda: db,
    )
    monkeypatch.setattr(
        rabbitmq_consumer,
        "create_observer",
        lambda session: observer,
    )

    channel = Mock()
    method = Mock(delivery_tag=10)

    payload = {
        "event_type": "PaymentCompleted",
        "payment_id": "payment-1",
        "user_id": "user-1",
        "payment_reference": "PAY-123",
        "event_id": "event-123",
    }

    process_message(
        channel,
        method,
        None,
        __import__("json").dumps(payload).encode("utf-8"),
    )

    observer.handle.assert_called_once()
    assert observer.handle.call_args.args[0].event_id == "event-123"
    channel.basic_ack.assert_called_once_with(delivery_tag=10)
    channel.basic_nack.assert_not_called()
    db.close.assert_called_once()


def test_process_message_rejects_invalid_event(monkeypatch):
    db = Mock()

    monkeypatch.setattr(
        rabbitmq_consumer,
        "SessionLocal",
        lambda: db,
    )

    channel = Mock()
    method = Mock(delivery_tag=20)

    payload = {
        "event_type": "PaymentCompleted",
        "payment_id": "payment-1",
        "user_id": "user-1",
        "payment_reference": "PAY-123",
    }

    process_message(
        channel,
        method,
        None,
        __import__("json").dumps(payload).encode("utf-8"),
    )

    db.rollback.assert_called_once()
    channel.basic_nack.assert_called_once_with(
        delivery_tag=20,
        requeue=False,
    )
    channel.basic_ack.assert_not_called()
    db.close.assert_called_once()


def test_process_message_requeues_when_processing_fails(monkeypatch):
    db = Mock()
    observer = Mock()
    observer.handle.side_effect = RuntimeError("Database unavailable")

    monkeypatch.setattr(
        rabbitmq_consumer,
        "SessionLocal",
        lambda: db,
    )
    monkeypatch.setattr(
        rabbitmq_consumer,
        "create_observer",
        lambda session: observer,
    )

    channel = Mock()
    method = Mock(delivery_tag=30)

    payload = {
        "event_type": "PaymentCompleted",
        "payment_id": "payment-1",
        "user_id": "user-1",
        "payment_reference": "PAY-123",
        "event_id": "event-123",
    }

    process_message(
        channel,
        method,
        None,
        __import__("json").dumps(payload).encode("utf-8"),
    )

    db.rollback.assert_called_once()
    channel.basic_nack.assert_called_once_with(
        delivery_tag=30,
        requeue=True,
    )
    channel.basic_ack.assert_not_called()
    db.close.assert_called_once()
