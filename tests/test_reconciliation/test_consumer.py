import json
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.modules.reconciliation.consumer import ReconciliationConsumer


@pytest.fixture(autouse=True)
def mock_settlement_lock():
    with patch("app.modules.reconciliation.consumer.settlement_file_lock") as lock:
        yield lock



@pytest.fixture
def publisher():
    return MagicMock()


@pytest.fixture
def consumer(publisher):
    return ReconciliationConsumer(publisher=publisher)


@pytest.fixture
def message():
    return {
        "event_type": "SettlementFileReceived",
        "settlement_file_id": str(uuid4()),
    }


@pytest.fixture
def report():
    return {
        "total_payments": 10,
        "matched": 8,
        "discrepancies": 2,
    }


@pytest.fixture
def delivery():
    channel = MagicMock()
    method = MagicMock()

    method.delivery_tag = 1
    method.redelivered = False

    return channel, method


def test_process_new_settlement(
    consumer,
    publisher,
    message,
    report,
    mock_settlement_lock,
):
    with (
        patch(
            "app.modules.reconciliation.consumer.SessionLocal"
        ),
        patch(
            "app.modules.reconciliation.consumer.ReconciliationRepository"
        ),
        patch(
            "app.modules.reconciliation.consumer.SettlementStorage"
        ) as storage,
        patch(
            "app.modules.reconciliation.consumer.ReconciliationWorkflow"
        ) as workflow,
    ):
        storage.return_value.is_processed.return_value = False
        storage.return_value.is_event_published.return_value = False

        workflow.return_value.process_existing_file.return_value = report

        consumer.process_event(message)
        mock_settlement_lock.return_value.__enter__.assert_called_once()
        mock_settlement_lock.return_value.__exit__.assert_called_once()

        workflow.return_value.process_existing_file.assert_called_once_with(
            message["settlement_file_id"]
        )

        publisher.publish_reconciliation_completed.assert_called_once()

        event = (
            publisher.publish_reconciliation_completed
            .call_args.args[0]
        )

        assert event.settlement_file_id == message["settlement_file_id"]
        assert event.total_payments == 10
        assert event.matched == 8
        assert event.discrepancies == 2

        storage.return_value.mark_event_published.assert_called_once_with(
            message["settlement_file_id"]
        )


def test_processed_file_is_not_processed_again(
    consumer,
    publisher,
    message,
    report,
):
    with (
        patch(
            "app.modules.reconciliation.consumer.SessionLocal"
        ),
        patch(
            "app.modules.reconciliation.consumer.ReconciliationRepository"
        ),
        patch(
            "app.modules.reconciliation.consumer.SettlementStorage"
        ) as storage,
        patch(
            "app.modules.reconciliation.consumer.ReconciliationWorkflow"
        ) as workflow,
        patch(
            "app.modules.reconciliation.consumer.ReconciliationReportService"
        ) as report_service,
    ):
        storage.return_value.is_processed.return_value = True
        storage.return_value.is_event_published.return_value = False

        report_service.return_value.get_report.return_value = report

        consumer.process_event(message)

        workflow.assert_not_called()

        report_service.return_value.get_report.assert_called_once_with(
            message["settlement_file_id"]
        )

        publisher.publish_reconciliation_completed.assert_called_once()

        storage.return_value.mark_event_published.assert_called_once_with(
            message["settlement_file_id"]
        )


def test_already_published_file_is_skipped(
    consumer,
    publisher,
    message,
):
    with (
        patch(
            "app.modules.reconciliation.consumer.SessionLocal"
        ) as session,
        patch(
            "app.modules.reconciliation.consumer.SettlementStorage"
        ) as storage,
        patch(
            "app.modules.reconciliation.consumer.ReconciliationWorkflow"
        ) as workflow,
        patch(
            "app.modules.reconciliation.consumer.ReconciliationReportService"
        ) as report_service,
    ):
        storage.return_value.is_processed.return_value = True
        storage.return_value.is_event_published.return_value = True

        consumer.process_event(message)

        session.assert_not_called()
        workflow.assert_not_called()
        report_service.assert_not_called()

        publisher.publish_reconciliation_completed.assert_not_called()

        storage.return_value.mark_event_published.assert_not_called()


def test_publishing_failure_does_not_create_marker(
    consumer,
    publisher,
    message,
    report,
):
    publisher.publish_reconciliation_completed.side_effect = (
        RuntimeError("Publishing failed")
    )

    with (
        patch(
            "app.modules.reconciliation.consumer.SessionLocal"
        ),
        patch(
            "app.modules.reconciliation.consumer.ReconciliationRepository"
        ),
        patch(
            "app.modules.reconciliation.consumer.SettlementStorage"
        ) as storage,
        patch(
            "app.modules.reconciliation.consumer.ReconciliationWorkflow"
        ) as workflow,
    ):
        storage.return_value.is_processed.return_value = False
        storage.return_value.is_event_published.return_value = False

        workflow.return_value.process_existing_file.return_value = report

        with pytest.raises(RuntimeError, match="Publishing failed"):
            consumer.process_event(message)

        publisher.publish_reconciliation_completed.assert_called_once()

        storage.return_value.mark_event_published.assert_not_called()


def test_unsupported_event_type(consumer):
    payload = {
        "event_type": "PaymentCompleted",
        "settlement_file_id": str(uuid4()),
    }

    with pytest.raises(ValueError, match="Unsupported event type"):
        consumer.process_event(payload)


def test_invalid_file_id(consumer):
    payload = {
        "event_type": "SettlementFileReceived",
        "settlement_file_id": "invalid-id",
    }

    with pytest.raises(ValueError):
        consumer.process_event(payload)


def test_successful_message_is_acknowledged(
    consumer,
    message,
    delivery,
):
    channel, method = delivery

    with patch.object(consumer, "process_event") as process:
        consumer.on_message(
            channel,
            method,
            None,
            json.dumps(message).encode(),
        )

    process.assert_called_once_with(message)

    channel.basic_ack.assert_called_once_with(
        delivery_tag=1,
    )

    channel.basic_nack.assert_not_called()


def test_invalid_json_is_rejected(
    consumer,
    delivery,
):
    channel, method = delivery

    consumer.on_message(
        channel,
        method,
        None,
        b"invalid-json",
    )

    channel.basic_nack.assert_called_once_with(
        delivery_tag=1,
        requeue=False,
    )

    channel.basic_ack.assert_not_called()


def test_non_dictionary_payload_is_rejected(
    consumer,
    delivery,
):
    channel, method = delivery

    consumer.on_message(
        channel,
        method,
        None,
        b"[]",
    )

    channel.basic_nack.assert_called_once_with(
        delivery_tag=1,
        requeue=False,
    )

    channel.basic_ack.assert_not_called()


def test_missing_file_id_is_rejected(
    consumer,
    delivery,
):
    channel, method = delivery

    payload = {
        "event_type": "SettlementFileReceived",
    }

    consumer.on_message(
        channel,
        method,
        None,
        json.dumps(payload).encode(),
    )

    channel.basic_nack.assert_called_once_with(
        delivery_tag=1,
        requeue=False,
    )

    channel.basic_ack.assert_not_called()


def test_processing_failure_requeues_message(
    consumer,
    message,
    delivery,
):
    channel, method = delivery

    with patch.object(
        consumer,
        "process_event",
        side_effect=RuntimeError("Processing failed"),
    ):
        consumer.on_message(
            channel,
            method,
            None,
            json.dumps(message).encode(),
        )

    channel.basic_nack.assert_called_once_with(
        delivery_tag=1,
        requeue=True,
    )

    channel.basic_ack.assert_not_called()


def test_repeated_failure_does_not_requeue(
    consumer,
    message,
    delivery,
):
    channel, method = delivery

    method.redelivered = True

    with patch.object(
        consumer,
        "process_event",
        side_effect=RuntimeError("Processing failed again"),
    ):
        consumer.on_message(
            channel,
            method,
            None,
            json.dumps(message).encode(),
        )

    channel.basic_nack.assert_called_once_with(
        delivery_tag=1,
        requeue=False,
    )

    channel.basic_ack.assert_not_called()

def test_lock_failure_prevents_processing(consumer, message, mock_settlement_lock):
    mock_settlement_lock.side_effect = RuntimeError("Lock unavailable")
    with (
        patch("app.modules.reconciliation.consumer.SettlementStorage") as storage,
        pytest.raises(RuntimeError, match="Lock unavailable"),
    ):
        consumer.process_event(message)
    storage.assert_not_called()
    consumer.publisher.publish_reconciliation_completed.assert_not_called()
