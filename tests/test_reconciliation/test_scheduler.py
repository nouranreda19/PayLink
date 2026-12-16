from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest

from app.modules.reconciliation.events import reconciliation_completion_id
from app.modules.reconciliation.locking import SettlementLockError
from app.modules.reconciliation.publisher import ReconciliationPublisher
from app.modules.reconciliation.repository import ReconciliationRepository
from app.modules.reconciliation.scheduler import ReconciliationScheduler
from app.modules.reconciliation.storage import SettlementStorage


@pytest.fixture(autouse=True)
def mock_settlement_lock(monkeypatch):
    lock = Mock(side_effect=lambda *_args: nullcontext())
    monkeypatch.setattr("app.modules.reconciliation.scheduler.settlement_file_lock", lock)
    return lock


@pytest.fixture
def scheduler():

    repository = Mock(spec=ReconciliationRepository)
    repository.db = Mock()

    storage = Mock(spec=SettlementStorage)
    storage.is_processed.return_value = False
    storage.is_event_published.return_value = False

    publisher = Mock(spec=ReconciliationPublisher)

    scheduler = ReconciliationScheduler(
        repository,
        storage,
        publisher,
    )

    scheduler.workflow = Mock()

    scheduler.workflow.process_existing_file.return_value = {
        "total_payments": 10,
        "matched": 8,
        "discrepancies": 2,
    }

    return scheduler


def test_get_pending_file_ids(scheduler):

    first = str(uuid4())
    second = str(uuid4())
    third = str(uuid4())

    scheduler.repository.get_settlement_files.return_value = [
        SimpleNamespace(id=first),
        SimpleNamespace(id=second),
        SimpleNamespace(id=third),
    ]

    scheduler.storage.is_processed.side_effect = [
        False,
        True,
        True,
    ]

    scheduler.storage.is_event_published.side_effect = [
        True,
        False,
    ]

    result = scheduler.get_pending_file_ids()

    assert result == [first, third]


def test_no_settlement_files(scheduler):

    scheduler.repository.get_settlement_files.return_value = []

    result = scheduler.run_pending_files()

    assert result == {
        "total": 0,
        "processed": 0,
        "failed": 0,
    }

    scheduler.workflow.process_existing_file.assert_not_called()

    scheduler.publisher.publish_reconciliation_completed.assert_not_called()


def test_skip_processed_files(scheduler):

    file_id = str(uuid4())

    scheduler.repository.get_settlement_files.return_value = [
        SimpleNamespace(id=file_id),
    ]

    scheduler.storage.is_processed.return_value = True
    scheduler.storage.is_event_published.return_value = True

    result = scheduler.run_pending_files()

    assert result["total"] == 0

    scheduler.workflow.process_existing_file.assert_not_called()

    scheduler.publisher.publish_reconciliation_completed.assert_not_called()


def test_process_pending_file(scheduler):

    file_id = str(uuid4())

    scheduler.repository.get_settlement_files.return_value = [
        SimpleNamespace(id=file_id),
    ]

    result = scheduler.run_pending_files()

    assert result == {
        "total": 1,
        "processed": 1,
        "failed": 0,
    }

    scheduler.workflow.process_existing_file.assert_called_once_with(
        file_id
    )

    scheduler.publisher.publish_reconciliation_completed.assert_called_once()

    event = (
        scheduler.publisher.publish_reconciliation_completed
        .call_args.args[0]
    )

    assert event.settlement_file_id == file_id
    assert event.total_payments == 10
    assert event.matched == 8
    assert event.discrepancies == 2
    assert event.event_id == reconciliation_completion_id(file_id)

    scheduler.storage.mark_event_published.assert_called_once_with(
        file_id
    )


def test_process_multiple_files(scheduler):

    scheduler.repository.get_settlement_files.return_value = [
        SimpleNamespace(id=str(uuid4())),
        SimpleNamespace(id=str(uuid4())),
    ]

    result = scheduler.run_pending_files()

    assert result == {
        "total": 2,
        "processed": 2,
        "failed": 0,
    }

    assert (
        scheduler.workflow.process_existing_file.call_count == 2
    )

    assert (
        scheduler.publisher.publish_reconciliation_completed.call_count == 2
    )

    assert scheduler.storage.mark_event_published.call_count == 2


def test_continue_after_file_failure(scheduler):

    scheduler.repository.get_settlement_files.return_value = [
        SimpleNamespace(id=str(uuid4())),
        SimpleNamespace(id=str(uuid4())),
    ]

    scheduler.workflow.process_existing_file.side_effect = [
        ValueError("Invalid settlement file"),
        {
            "total_payments": 5,
            "matched": 4,
            "discrepancies": 1,
        },
    ]

    result = scheduler.run_pending_files()

    assert result == {
        "total": 2,
        "processed": 1,
        "failed": 1,
    }

    scheduler.repository.db.rollback.assert_called_once()

    assert (
        scheduler.workflow.process_existing_file.call_count == 2
    )

    scheduler.publisher.publish_reconciliation_completed.assert_called_once()


def test_all_files_fail(scheduler):

    scheduler.repository.get_settlement_files.return_value = [
        SimpleNamespace(id=str(uuid4())),
        SimpleNamespace(id=str(uuid4())),
    ]

    scheduler.workflow.process_existing_file.side_effect = (
        FileNotFoundError("CSV file not found")
    )

    result = scheduler.run_pending_files()

    assert result == {
        "total": 2,
        "processed": 0,
        "failed": 2,
    }

    assert scheduler.repository.db.rollback.call_count == 2

    scheduler.publisher.publish_reconciliation_completed.assert_not_called()

    scheduler.storage.mark_event_published.assert_not_called()


def test_processed_file_with_unpublished_event(scheduler):

    file_id = str(uuid4())

    scheduler.repository.get_settlement_files.return_value = [
        SimpleNamespace(id=file_id),
    ]

    scheduler.storage.is_processed.return_value = True
    scheduler.storage.is_event_published.return_value = False

    report = {
        "total_payments": 10,
        "matched": 8,
        "discrepancies": 2,
    }

    with patch(
        "app.modules.reconciliation.scheduler.ReconciliationReportService"
    ) as report_service:

        report_service.return_value.get_report.return_value = report

        result = scheduler.run_pending_files()

        report_service.return_value.get_report.assert_called_once_with(
            file_id
        )

    assert result == {
        "total": 1,
        "processed": 1,
        "failed": 0,
    }

    scheduler.workflow.process_existing_file.assert_not_called()

    scheduler.publisher.publish_reconciliation_completed.assert_called_once()

    scheduler.storage.mark_event_published.assert_called_once_with(
        file_id
    )


def test_publishing_failure_does_not_create_marker(scheduler):

    file_id = str(uuid4())

    scheduler.repository.get_settlement_files.return_value = [
        SimpleNamespace(id=file_id),
    ]

    scheduler.publisher.publish_reconciliation_completed.side_effect = (
        RuntimeError("RabbitMQ unavailable")
    )

    result = scheduler.run_pending_files()

    assert result == {
        "total": 1,
        "processed": 0,
        "failed": 1,
    }

    scheduler.workflow.process_existing_file.assert_called_once_with(
        file_id
    )

    scheduler.storage.mark_event_published.assert_not_called()

    scheduler.repository.db.rollback.assert_called_once()


def test_retry_publishing_without_reprocessing(tmp_path):

    file_id = str(uuid4())

    repository = Mock(spec=ReconciliationRepository)
    repository.db = Mock()

    repository.get_settlement_files.return_value = [
        SimpleNamespace(id=file_id),
    ]

    storage = SettlementStorage(tmp_path)
    storage.save(file_id, "test content")

    publisher = Mock(spec=ReconciliationPublisher)

    publisher.publish_reconciliation_completed.side_effect = [
        RuntimeError("RabbitMQ unavailable"),
        None,
    ]

    scheduler = ReconciliationScheduler(
        repository,
        storage,
        publisher,
    )

    scheduler.workflow = Mock()

    report = {
        "total_payments": 10,
        "matched": 8,
        "discrepancies": 2,
    }

    def process_file(settlement_file_id):
        storage.mark_processed(settlement_file_id)
        return report

    scheduler.workflow.process_existing_file.side_effect = process_file

    first_result = scheduler.run_pending_files()

    assert first_result == {
        "total": 1,
        "processed": 0,
        "failed": 1,
    }

    assert storage.is_processed(file_id)
    assert not storage.is_event_published(file_id)

    with patch(
        "app.modules.reconciliation.scheduler.ReconciliationReportService"
    ) as report_service:

        report_service.return_value.get_report.return_value = report

        second_result = scheduler.run_pending_files()

        report_service.return_value.get_report.assert_called_once_with(
            file_id
        )

    assert second_result == {
        "total": 1,
        "processed": 1,
        "failed": 0,
    }

    assert storage.is_event_published(file_id)

    scheduler.workflow.process_existing_file.assert_called_once_with(
        file_id
    )

    calls = (
        publisher.publish_reconciliation_completed.call_args_list
    )

    assert len(calls) == 2

    assert (
        calls[0].args[0].event_id
        == calls[1].args[0].event_id
        == reconciliation_completion_id(file_id)
    )

    third_result = scheduler.run_pending_files()

    assert third_result == {
        "total": 0,
        "processed": 0,
        "failed": 0,
    }

    assert publisher.publish_reconciliation_completed.call_count == 2

def test_lock_failure_skips_processing(scheduler, mock_settlement_lock):
    file_id = str(uuid4())
    scheduler.repository.get_settlement_files.return_value = [SimpleNamespace(id=file_id)]
    mock_settlement_lock.side_effect = SettlementLockError("busy")
    assert scheduler.run_pending_files() == {"total": 1, "processed": 0, "failed": 1}
    scheduler.workflow.process_existing_file.assert_not_called()
    scheduler.publisher.publish_reconciliation_completed.assert_not_called()
