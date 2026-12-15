from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.modules.reconciliation.repository import ReconciliationRepository
from app.modules.reconciliation.scheduler import ReconciliationScheduler
from app.modules.reconciliation.storage import SettlementStorage


@pytest.fixture
def scheduler():

    repository = Mock(spec=ReconciliationRepository)
    repository.db = Mock()

    storage = Mock(spec=SettlementStorage)

    scheduler = ReconciliationScheduler(
        repository,
        storage,
    )

    scheduler.workflow = Mock()

    return scheduler


def test_get_pending_file_ids(scheduler):

    scheduler.repository.get_settlement_files.return_value = [
        SimpleNamespace(id="file-1"),
        SimpleNamespace(id="file-2"),
        SimpleNamespace(id="file-3"),
    ]

    scheduler.storage.is_processed.side_effect = [
        False,
        True,
        False,
    ]

    result = scheduler.get_pending_file_ids()

    assert result == ["file-1", "file-3"]


def test_no_settlement_files(scheduler):

    scheduler.repository.get_settlement_files.return_value = []

    result = scheduler.run_pending_files()

    assert result == {
        "total": 0,
        "processed": 0,
        "failed": 0,
    }

    scheduler.workflow.process_existing_file.assert_not_called()


def test_skip_processed_files(scheduler):

    scheduler.repository.get_settlement_files.return_value = [
        SimpleNamespace(id="file-1"),
    ]

    scheduler.storage.is_processed.return_value = True

    result = scheduler.run_pending_files()

    assert result["total"] == 0

    scheduler.workflow.process_existing_file.assert_not_called()


def test_process_pending_file(scheduler):

    scheduler.repository.get_settlement_files.return_value = [
        SimpleNamespace(id="file-1"),
    ]

    scheduler.storage.is_processed.return_value = False

    result = scheduler.run_pending_files()

    assert result == {
        "total": 1,
        "processed": 1,
        "failed": 0,
    }

    scheduler.workflow.process_existing_file.assert_called_once_with(
        "file-1"
    )


def test_process_multiple_files(scheduler):

    scheduler.repository.get_settlement_files.return_value = [
        SimpleNamespace(id="file-1"),
        SimpleNamespace(id="file-2"),
    ]

    scheduler.storage.is_processed.return_value = False

    result = scheduler.run_pending_files()

    assert result == {
        "total": 2,
        "processed": 2,
        "failed": 0,
    }

    assert (
        scheduler.workflow.process_existing_file.call_count == 2
    )


def test_continue_after_file_failure(scheduler):

    scheduler.repository.get_settlement_files.return_value = [
        SimpleNamespace(id="file-1"),
        SimpleNamespace(id="file-2"),
    ]

    scheduler.storage.is_processed.return_value = False

    scheduler.workflow.process_existing_file.side_effect = [
        ValueError("Invalid settlement file"),
        {},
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


def test_all_files_fail(scheduler):

    scheduler.repository.get_settlement_files.return_value = [
        SimpleNamespace(id="file-1"),
        SimpleNamespace(id="file-2"),
    ]

    scheduler.storage.is_processed.return_value = False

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