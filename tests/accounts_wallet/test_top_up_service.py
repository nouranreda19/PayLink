
from decimal import Decimal
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.modules.accounts_wallet.service.top_up_service import TopUpService
from app.shared.clock import FakeClock
from app.shared.ports.audit_service import AuditActor
from app.shared.ports.top_up_port import (
    TopUpMethod,
    TopUpResult,
    TopUpStatus,
)


def create_service():
    db = MagicMock()
    top_up_port = MagicMock()
    wallet_port = MagicMock()
    audit_service = MagicMock()

    service = TopUpService(
        db=db,
        clock=FakeClock(),
        top_up_port=top_up_port,
        wallet_port=wallet_port,
        audit_service=audit_service,
    )

    return service, db, top_up_port, wallet_port, audit_service


def test_successful_top_up_credits_wallet_and_records_audit():
    service, db, top_up_port, wallet_port, audit_service = create_service()

    wallet_id = uuid4()
    amount = Decimal("200.00")
    actor = AuditActor(actor_id="customer-1", actor_role="CUSTOMER")

    top_up_port.process_top_up.return_value = TopUpResult(
        status=TopUpStatus.SUCCESS,
    )

    result = service.top_up(
        wallet_id=wallet_id,
        amount=amount,
        method=TopUpMethod.CARD,
        actor=actor,
    )

    assert result.status == TopUpStatus.SUCCESS

    wallet_port.credit.assert_called_once_with(
        wallet_id=wallet_id,
        amount=amount,
        reason="Wallet top-up via CARD",
        entry_type="TOP_UP",
        actor=actor,
    )

    audit_service.record.assert_called_once()
    db.commit.assert_called_once()
    db.rollback.assert_not_called()


def test_failed_top_up_does_not_credit_wallet_or_record_audit():
    service, db, top_up_port, wallet_port, audit_service = create_service()

    top_up_port.process_top_up.return_value = TopUpResult(
        status=TopUpStatus.FAILED,
        reason="Simulated top-up payment failed.",
    )

    result = service.top_up(
        wallet_id=uuid4(),
        amount=Decimal("200.00"),
        method=TopUpMethod.CARD,
        actor=AuditActor(actor_id="customer-1", actor_role="CUSTOMER"),
    )

    assert result.status == TopUpStatus.FAILED

    wallet_port.credit.assert_not_called()
    audit_service.record.assert_not_called()
    db.commit.assert_not_called()
    db.rollback.assert_not_called()


def test_top_up_rolls_back_when_audit_recording_fails():
    service, db, top_up_port, wallet_port, audit_service = create_service()

    top_up_port.process_top_up.return_value = TopUpResult(
        status=TopUpStatus.SUCCESS,
    )

    audit_service.record.side_effect = RuntimeError("Audit failure")

    with pytest.raises(RuntimeError, match="Audit failure"):
        service.top_up(
            wallet_id=uuid4(),
            amount=Decimal("200.00"),
            method=TopUpMethod.AGENT_CASH,
            actor=AuditActor(actor_id="agent-1", actor_role="AGENT"),
        )

    wallet_port.credit.assert_called_once()
    db.commit.assert_not_called()
    db.rollback.assert_called_once()
