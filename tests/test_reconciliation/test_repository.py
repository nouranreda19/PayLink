from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.modules.accounts_wallet.models
import app.modules.biller_catalog.models
import app.modules.payments.models  # noqa: F401
from app.modules.reconciliation.models import (
    ReconciliationItem,
    SettlementFile,
)
from app.modules.reconciliation.repository import (
    ReconciliationRepository,
)


@pytest.fixture
def repository():
    engine = create_engine("sqlite:///:memory:")

    SettlementFile.__table__.create(engine)
    ReconciliationItem.__table__.create(engine)

    with Session(engine) as db:
        yield ReconciliationRepository(db)

    engine.dispose()


def create_settlement_file(file_id="file-1"):
    return SettlementFile(
        id=file_id,
        biller_id="biller-1",
        settlement_date=date(2026, 12, 13),
        file_name="settlement.csv",
        uploaded_at=datetime.now(UTC),
    )


def create_item(file_id="file-1", reference="PAY-001"):
    return ReconciliationItem(
        settlement_file_id=file_id,
        payment_id=None,
        payment_reference=reference,
        file_amount=Decimal("100.00"),
        file_status="Completed",
        paylink_state=None,
        resolution_status="MISSING_IN_PAYLINK",
        notes="Payment not found",
    )


def test_save_report(repository):
    settlement_file = create_settlement_file()
    items = [create_item()]

    repository.save_report(settlement_file, items)

    saved_file = repository.db.get(
        SettlementFile, "file-1"
    )

    assert saved_file is not None
    assert saved_file.file_name == "settlement.csv"

    saved_items = repository.db.query(
        ReconciliationItem
    ).all()

    assert len(saved_items) == 1
    assert saved_items[0].payment_reference == "PAY-001"


def test_get_settlement_file(repository):
    settlement_file = create_settlement_file()

    repository.db.add(settlement_file)
    repository.db.commit()

    result = repository.get_settlement_file("file-1")

    assert result is not None
    assert result.id == "file-1"


def test_get_nonexistent_file(repository):
    result = repository.get_settlement_file("missing-file")

    assert result is None


def test_get_report(repository):
    settlement_file = create_settlement_file()

    repository.db.add(settlement_file)
    repository.db.add_all([
        create_item(reference="PAY-001"),
        create_item(reference="PAY-002"),
    ])
    repository.db.commit()

    results = repository.get_report("file-1")

    assert len(results) == 2

    references = {
        item.payment_reference for item in results
    }

    assert references == {"PAY-001", "PAY-002"}


def test_get_report_for_specific_file(repository):
    repository.db.add_all([
        create_settlement_file("file-1"),
        create_settlement_file("file-2"),
    ])

    repository.db.add_all([
        create_item("file-1", "PAY-001"),
        create_item("file-2", "PAY-002"),
    ])

    repository.db.commit()

    results = repository.get_report("file-1")

    assert len(results) == 1
    assert results[0].payment_reference == "PAY-001"


def test_empty_report(repository):
    results = repository.get_report("missing-file")

    assert results == []


def test_save_report_without_items(repository):
    settlement_file = create_settlement_file()

    repository.save_report(settlement_file, [])

    saved_file = repository.db.get(
        SettlementFile, "file-1"
    )

    assert saved_file is not None

    assert repository.db.query(
        ReconciliationItem
    ).count() == 0