from datetime import date
from unittest.mock import Mock

import pytest

from app.modules.reconciliation.models import (
    ReconciliationItem,
    SettlementFile,
)
from app.modules.reconciliation.report import ReconciliationReportService
from app.modules.reconciliation.repository import ReconciliationRepository


def create_repository(statuses):
    repository = Mock(spec=ReconciliationRepository)

    repository.get_settlement_file.return_value = SettlementFile(
        id="file-1",
        biller_id="biller-1",
        settlement_date=date(2026, 12, 13),
        file_name="settlement.csv",
    )

    repository.get_report.return_value = [
        ReconciliationItem(resolution_status=status)
        for status in statuses
    ]

    return repository


def test_report_summary():
    repository = create_repository([
        "MATCHED",
        "MATCHED",
        "AMOUNT_MISMATCH",
        "SUPPORT_REVIEW",
    ])

    service = ReconciliationReportService(repository)

    report = service.get_report("file-1")

    assert report["total_payments"] == 4
    assert report["matched"] == 2
    assert report["discrepancies"] == 2

    assert report["status_counts"] == {
        "MATCHED": 2,
        "AMOUNT_MISMATCH": 1,
        "SUPPORT_REVIEW": 1,
    }


def test_report_without_discrepancies():
    repository = create_repository([
        "MATCHED",
        "MATCHED",
    ])

    service = ReconciliationReportService(repository)

    report = service.get_report("file-1")

    assert report["matched"] == 2
    assert report["discrepancies"] == 0


def test_empty_report():
    repository = create_repository([])

    service = ReconciliationReportService(repository)

    report = service.get_report("file-1")

    assert report["total_payments"] == 0
    assert report["matched"] == 0
    assert report["discrepancies"] == 0
    assert report["status_counts"] == {}


def test_report_for_nonexistent_file():
    repository = Mock(spec=ReconciliationRepository)

    repository.get_settlement_file.return_value = None

    service = ReconciliationReportService(repository)

    with pytest.raises(ValueError, match="Settlement file not found"):
        service.get_report("missing-file")

    repository.get_report.assert_not_called()