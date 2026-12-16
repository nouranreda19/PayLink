from uuid import uuid4

from app.modules.reconciliation.events import (
    ReconciliationCompleted,
    SettlementFileReceived,
)


def test_settlement_event_has_stable_payload():
    event = SettlementFileReceived(
        settlement_file_id=str(uuid4()),
    )

    assert event.to_dict() == event.to_dict()


def test_completed_event_has_stable_payload():
    event = ReconciliationCompleted(
        settlement_file_id=str(uuid4()),
        total_payments=10,
        matched=8,
        discrepancies=2,
    )

    assert event.to_dict() == event.to_dict()


def test_different_events_have_different_ids():
    file_id = str(uuid4())

    first = SettlementFileReceived(file_id)
    second = SettlementFileReceived(file_id)

    assert first.event_id != second.event_id