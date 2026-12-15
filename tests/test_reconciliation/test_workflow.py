from datetime import UTC, date, datetime
from unittest.mock import Mock

import pytest

from app.modules.reconciliation.repository import ReconciliationRepository
from app.modules.reconciliation.workflow import ReconciliationWorkflow


def test_run_reconciliation():
    repository = Mock(spec=ReconciliationRepository)
    workflow = ReconciliationWorkflow(repository)

    content = (
        "payment_reference,amount,status\n"
        "PAY-001,100.00,Completed\n"
    )

    result = workflow.run(
        biller_id="biller-1",
        settlement_date=date(2026, 12, 13),
        file_name="settlement.csv",
        content=content,
        payments=[],
        uploaded_at=datetime.now(UTC),
    )

    assert result.biller_id == "biller-1"
    assert result.file_name == "settlement.csv"

    repository.save_report.assert_called_once()

    saved_file, items = repository.save_report.call_args.args

    assert saved_file.id == result.id
    assert len(items) == 1
    assert items[0].payment_reference == "PAY-001"
    assert items[0].resolution_status == "MISSING_IN_PAYLINK"


def test_invalid_csv_is_not_saved():
    repository = Mock(spec=ReconciliationRepository)
    workflow = ReconciliationWorkflow(repository)

    with pytest.raises(ValueError):
        workflow.run(
            biller_id="biller-1",
            settlement_date=date(2026, 12, 13),
            file_name="invalid.csv",
            content="invalid content",
            payments=[],
            uploaded_at=datetime.now(UTC),
        )

    repository.save_report.assert_not_called()


def test_duplicate_references_are_not_saved():
    repository = Mock(spec=ReconciliationRepository)
    workflow = ReconciliationWorkflow(repository)

    content = (
        "payment_reference,amount,status\n"
        "PAY-001,100.00,Completed\n"
        "PAY-001,100.00,Completed\n"
    )

    with pytest.raises(ValueError, match="Duplicate"):
        workflow.run(
            biller_id="biller-1",
            settlement_date=date(2026, 12, 13),
            file_name="duplicate.csv",
            content=content,
            payments=[],
            uploaded_at=datetime.now(UTC),
        )

    repository.save_report.assert_not_called()