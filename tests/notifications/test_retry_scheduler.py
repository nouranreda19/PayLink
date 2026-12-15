
from unittest.mock import Mock

import pytest

from app.modules.notifications.service import rabbitmq_consumer


def test_retry_notifications_once_processes_due_notifications(monkeypatch):
    db = Mock()
    service = Mock()
    service.retry_due_notifications.return_value = 2

    monkeypatch.setattr(
        rabbitmq_consumer,
        "SessionLocal",
        lambda: db,
    )
    monkeypatch.setattr(
        rabbitmq_consumer,
        "create_notification_service",
        lambda session: service,
    )

    result = rabbitmq_consumer.retry_notifications_once()

    assert result == 2
    service.retry_due_notifications.assert_called_once()
    db.close.assert_called_once()
    db.rollback.assert_not_called()


def test_retry_notifications_once_rolls_back_on_error(monkeypatch):
    db = Mock()
    service = Mock()

    service.retry_due_notifications.side_effect = RuntimeError(
        "Database unavailable"
    )

    monkeypatch.setattr(
        rabbitmq_consumer,
        "SessionLocal",
        lambda: db,
    )
    monkeypatch.setattr(
        rabbitmq_consumer,
        "create_notification_service",
        lambda session: service,
    )

    with pytest.raises(RuntimeError, match="Database unavailable"):
        rabbitmq_consumer.retry_notifications_once()

    db.rollback.assert_called_once()
    db.close.assert_called_once()


def test_retry_scheduler_continues_after_failed_cycle(monkeypatch):
    stop_event = Mock()
    stop_event.is_set.return_value = False
    stop_event.wait.side_effect = [False, True]

    retry = Mock(side_effect=[RuntimeError("Temporary error"), 1])

    monkeypatch.setattr(
        rabbitmq_consumer,
        "retry_notifications_once",
        retry,
    )

    rabbitmq_consumer.run_retry_scheduler(
        stop_event,
        poll_interval=7,
    )

    assert retry.call_count == 2
    assert stop_event.wait.call_count == 2
    stop_event.wait.assert_any_call(7)


def test_retry_scheduler_rejects_invalid_interval():
    stop_event = Mock()

    with pytest.raises(ValueError, match="positive"):
        rabbitmq_consumer.run_retry_scheduler(
            stop_event,
            poll_interval=0,
        )

    stop_event.is_set.assert_not_called()
