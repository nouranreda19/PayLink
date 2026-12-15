from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.modules.reconciliation.consumer import (
    ReconciliationConsumer,
)
from app.modules.reconciliation.events import (
    reconciliation_completion_id,
)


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


def test_duplicate_delivery_reuses_completion_id():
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
        storage.return_value.is_processed.side_effect = [
            False,
            True,
        ]

        workflow.return_value.process_existing_file.return_value = report
        report_service.return_value.get_report.return_value = report

        consumer.process_event(payload)
        consumer.process_event(payload)

        workflow.return_value.process_existing_file.assert_called_once_with(
            file_id
        )

        calls = (
            publisher.publish_reconciliation_completed
            .call_args_list
        )

        assert len(calls) == 2

        first_event = calls[0].args[0]
        second_event = calls[1].args[0]

        assert first_event.event_id == second_event.event_id


def test_retry_after_publishing_failure_reuses_event_id():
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
        storage.return_value.is_processed.side_effect = [
            False,
            True,
        ]

        workflow.return_value.process_existing_file.return_value = report
        report_service.return_value.get_report.return_value = report

        with pytest.raises(RuntimeError, match="Publishing failed"):
            consumer.process_event(payload)

        consumer.process_event(payload)

        workflow.return_value.process_existing_file.assert_called_once_with(
            file_id
        )

        calls = (
            publisher.publish_reconciliation_completed
            .call_args_list
        )

        assert len(calls) == 2
        assert calls[0].args[0].event_id == calls[1].args[0].event_id