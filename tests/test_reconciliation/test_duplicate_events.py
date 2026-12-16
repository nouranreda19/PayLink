from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.modules.reconciliation.consumer import ReconciliationConsumer
from app.modules.reconciliation.events import reconciliation_completion_id
from app.modules.reconciliation.storage import SettlementStorage


@pytest.fixture(autouse=True)
def mock_settlement_lock():
    with patch("app.modules.reconciliation.consumer.settlement_file_lock") as lock:
        yield lock



def test_same_file_has_same_completion_id():
    file_id = str(uuid4())

    assert (
        reconciliation_completion_id(file_id)
        == reconciliation_completion_id(file_id)
    )


def test_different_files_have_different_completion_ids():
    first = str(uuid4())
    second = str(uuid4())

    assert (
        reconciliation_completion_id(first)
        != reconciliation_completion_id(second)
    )


def test_completion_id_normalizes_uuid():
    file_id = str(uuid4())

    assert (
        reconciliation_completion_id(file_id)
        == reconciliation_completion_id(file_id.upper())
    )


def test_duplicate_delivery_does_not_publish_again(tmp_path):
    publisher = MagicMock()

    consumer = ReconciliationConsumer(
        publisher=publisher,
    )

    file_id = str(uuid4())

    payload = {
        "event_type": "SettlementFileReceived",
        "settlement_file_id": file_id,
    }

    report = {
        "total_payments": 10,
        "matched": 8,
        "discrepancies": 2,
    }

    storage = SettlementStorage(tmp_path)
    storage.save(file_id, "test content")

    def process_file(settlement_file_id):
        storage.mark_processed(settlement_file_id)
        return report

    with (
        patch(
            "app.modules.reconciliation.consumer.SessionLocal"
        ),
        patch(
            "app.modules.reconciliation.consumer.ReconciliationRepository"
        ),
        patch(
            "app.modules.reconciliation.consumer.SettlementStorage",
            return_value=storage,
        ),
        patch(
            "app.modules.reconciliation.consumer.ReconciliationWorkflow"
        ) as workflow,
        patch(
            "app.modules.reconciliation.consumer.ReconciliationReportService"
        ) as report_service,
    ):
        workflow.return_value.process_existing_file.side_effect = (
            process_file
        )

        consumer.process_event(payload)

        assert storage.is_processed(file_id)
        assert storage.is_event_published(file_id)

        consumer.process_event(payload)

        workflow.return_value.process_existing_file.assert_called_once_with(
            file_id
        )

        report_service.assert_not_called()

        publisher.publish_reconciliation_completed.assert_called_once()

        event = (
            publisher.publish_reconciliation_completed
            .call_args.args[0]
        )

        assert event.event_id == reconciliation_completion_id(file_id)


def test_retry_after_publishing_failure_reuses_event_id(tmp_path):
    publisher = MagicMock()

    publisher.publish_reconciliation_completed.side_effect = [
        RuntimeError("Publishing failed"),
        None,
    ]

    consumer = ReconciliationConsumer(
        publisher=publisher,
    )

    file_id = str(uuid4())

    payload = {
        "event_type": "SettlementFileReceived",
        "settlement_file_id": file_id,
    }

    report = {
        "total_payments": 5,
        "matched": 4,
        "discrepancies": 1,
    }

    storage = SettlementStorage(tmp_path)
    storage.save(file_id, "test content")

    def process_file(settlement_file_id):
        storage.mark_processed(settlement_file_id)
        return report

    with (
        patch(
            "app.modules.reconciliation.consumer.SessionLocal"
        ),
        patch(
            "app.modules.reconciliation.consumer.ReconciliationRepository"
        ),
        patch(
            "app.modules.reconciliation.consumer.SettlementStorage",
            return_value=storage,
        ),
        patch(
            "app.modules.reconciliation.consumer.ReconciliationWorkflow"
        ) as workflow,
        patch(
            "app.modules.reconciliation.consumer.ReconciliationReportService"
        ) as report_service,
    ):
        workflow.return_value.process_existing_file.side_effect = (
            process_file
        )

        report_service.return_value.get_report.return_value = report

        with pytest.raises(RuntimeError, match="Publishing failed"):
            consumer.process_event(payload)

        assert storage.is_processed(file_id)
        assert not storage.is_event_published(file_id)

        consumer.process_event(payload)

        assert storage.is_processed(file_id)
        assert storage.is_event_published(file_id)

        workflow.return_value.process_existing_file.assert_called_once_with(
            file_id
        )

        report_service.return_value.get_report.assert_called_once_with(
            file_id
        )

        calls = (
            publisher.publish_reconciliation_completed
            .call_args_list
        )

        assert len(calls) == 2

        assert (
            calls[0].args[0].event_id
            == calls[1].args[0].event_id
            == reconciliation_completion_id(file_id)
        )

        # Further duplicate deliveries must not publish again.
        consumer.process_event(payload)

        assert publisher.publish_reconciliation_completed.call_count == 2