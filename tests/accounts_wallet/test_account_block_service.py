from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.modules.accounts_wallet.service.account_block_service import (
    AccountAlreadyBlockedError,
    AccountBlockService,
    AccountNotBlockedError,
    AccountNotFoundError,
    InvalidAccountStatusError,
)
from app.shared.ports.audit_service import AuditActor


def create_service(
    status="ACTIVE",
    blocked_until=None,
    block_reason=None,
    user_exists=True,
):
    db = MagicMock()
    audit_service = MagicMock()
    user_id = uuid4()

    user = (
        SimpleNamespace(
            id=str(user_id),
            status=status,
            blocked_until=blocked_until,
            block_reason=block_reason,
        )
        if user_exists
        else None
    )

    db.query.return_value.filter.return_value.first.return_value = user

    service = AccountBlockService(
        db=db,
        audit_service=audit_service,
    )

    return service, db, audit_service, user, user_id


def test_support_can_block_active_account_and_record_audit():
    service, db, audit, user, user_id = create_service()
    actor = AuditActor("support-1", "SUPPORT")

    result = service.block_account(
        user_id=user_id,
        actor=actor,
        reason="Suspicious account activity",
    )

    assert result.status == "BLOCKED"
    assert result.blocked_until is None
    assert result.block_reason == "Suspicious account activity"

    audit.record.assert_called_once()

    audit_data = audit.record.call_args.kwargs

    assert audit_data["actor"] == actor
    assert audit_data["action"] == "ACCOUNT_BLOCKED"
    assert audit_data["entity_ref"].entity_type == "USER"
    assert audit_data["entity_ref"].entity_id == user_id
    assert audit_data["metadata"]["after"]["block_source"] == "SUPPORT"

    db.commit.assert_called_once()
    db.refresh.assert_called_once_with(user)
    db.rollback.assert_not_called()


def test_block_fails_when_user_does_not_exist():
    service, db, audit, _, user_id = create_service(
        user_exists=False,
    )

    with pytest.raises(AccountNotFoundError):
        service.block_account(
            user_id,
            AuditActor("support-1", "SUPPORT"),
            "Suspicious activity",
        )

    audit.record.assert_not_called()
    db.commit.assert_not_called()


def test_already_blocked_account_cannot_be_blocked_again():
    service, db, audit, _, user_id = create_service(
        status="BLOCKED",
        block_reason="Velocity limit exceeded",
    )

    with pytest.raises(AccountAlreadyBlockedError):
        service.block_account(
            user_id,
            AuditActor("support-1", "SUPPORT"),
            "Manual block",
        )

    audit.record.assert_not_called()
    db.commit.assert_not_called()


def test_inactive_account_cannot_be_blocked():
    service, db, audit, _, user_id = create_service(
        status="INACTIVE",
    )

    with pytest.raises(InvalidAccountStatusError):
        service.block_account(
            user_id,
            AuditActor("support-1", "SUPPORT"),
            "Manual block",
        )

    audit.record.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    "blocked_until",
    [
        None,
        datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
    ],
)
def test_support_can_unblock_manual_or_velocity_blocked_account(
    blocked_until,
):
    service, db, audit, user, user_id = create_service(
        status="BLOCKED",
        blocked_until=blocked_until,
        block_reason="Previous block reason",
    )

    actor = AuditActor("support-1", "SUPPORT")

    result = service.unblock_account(
        user_id=user_id,
        actor=actor,
        reason="Account reviewed and cleared",
    )

    assert result.status == "ACTIVE"
    assert result.blocked_until is None
    assert result.block_reason is None

    audit.record.assert_called_once()

    audit_data = audit.record.call_args.kwargs

    assert audit_data["actor"] == actor
    assert audit_data["action"] == "ACCOUNT_UNBLOCKED"
    assert audit_data["entity_ref"].entity_id == user_id
    assert audit_data["metadata"]["before"]["block_reason"] == (
        "Previous block reason"
    )
    assert audit_data["metadata"]["after"]["status"] == "ACTIVE"

    db.commit.assert_called_once()
    db.refresh.assert_called_once_with(user)
    db.rollback.assert_not_called()


def test_unblock_fails_when_user_does_not_exist():
    service, db, audit, _, user_id = create_service(
        user_exists=False,
    )

    with pytest.raises(AccountNotFoundError):
        service.unblock_account(
            user_id,
            AuditActor("support-1", "SUPPORT"),
            "Review completed",
        )

    audit.record.assert_not_called()
    db.commit.assert_not_called()


def test_active_account_cannot_be_unblocked():
    service, db, audit, _, user_id = create_service(
        status="ACTIVE",
    )

    with pytest.raises(AccountNotBlockedError):
        service.unblock_account(
            user_id,
            AuditActor("support-1", "SUPPORT"),
            "Review completed",
        )

    audit.record.assert_not_called()
    db.commit.assert_not_called()


def test_block_rolls_back_when_audit_recording_fails():
    service, db, audit, _, user_id = create_service()
    audit.record.side_effect = RuntimeError("Audit failure")

    with pytest.raises(RuntimeError, match="Audit failure"):
        service.block_account(
            user_id,
            AuditActor("support-1", "SUPPORT"),
            "Suspicious activity",
        )

    db.commit.assert_not_called()
    db.rollback.assert_called_once()