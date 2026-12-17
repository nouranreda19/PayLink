from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.modules.accounts_wallet.service.verification_service import (
    InvalidVerificationLevelError,
    UserAlreadyVerifiedError,
    UserNotFoundError,
    VerificationService,
)
from app.shared.ports.audit_service import AuditActor


def create_service(verification_level="basic", user_exists=True):
    db = MagicMock()
    audit_service = MagicMock()

    user = (
        SimpleNamespace(
            id=str(uuid4()),
            verification_level=verification_level,
        )
        if user_exists
        else None
    )

    db.query.return_value.filter.return_value.first.return_value = user

    service = VerificationService(
        db=db,
        audit_service=audit_service,
    )

    return service, db, audit_service, user


def test_upgrade_to_verified_updates_user_and_records_audit():
    service, db, audit, user = create_service()
    user_id = __import__("uuid").UUID(user.id)
    actor = AuditActor(actor_id="admin-1", actor_role="ADMIN")

    result = service.upgrade_to_verified(
        user_id=user_id,
        actor=actor,
        reason="Documents approved",
    )

    assert result.verification_level == "verified"
    audit.record.assert_called_once()

    audit_data = audit.record.call_args.kwargs
    assert audit_data["actor"] == actor
    assert audit_data["action"] == "USER_VERIFICATION_UPGRADED"
    assert audit_data["entity_ref"].entity_type == "USER"
    assert audit_data["entity_ref"].entity_id == user_id
    assert audit_data["reason"] == "Documents approved"
    assert audit_data["metadata"]["before"]["verification_level"] == "basic"
    assert audit_data["metadata"]["after"]["verification_level"] == "verified"

    db.commit.assert_called_once()
    db.refresh.assert_called_once_with(user)
    db.rollback.assert_not_called()


def test_upgrade_fails_when_user_does_not_exist():
    service, db, audit, _ = create_service(user_exists=False)

    with pytest.raises(UserNotFoundError):
        service.upgrade_to_verified(
            user_id=uuid4(),
            actor=AuditActor("admin-1", "ADMIN"),
            reason="Documents approved",
        )

    audit.record.assert_not_called()
    db.commit.assert_not_called()


def test_already_verified_user_cannot_be_upgraded_again():
    service, db, audit, user = create_service("verified")

    with pytest.raises(UserAlreadyVerifiedError):
        service.upgrade_to_verified(
            user_id=__import__("uuid").UUID(user.id),
            actor=AuditActor("admin-1", "ADMIN"),
            reason="Duplicate request",
        )

    audit.record.assert_not_called()
    db.commit.assert_not_called()


def test_invalid_verification_level_cannot_be_upgraded():
    service, db, audit, user = create_service("suspended")

    with pytest.raises(InvalidVerificationLevelError):
        service.upgrade_to_verified(
            user_id=__import__("uuid").UUID(user.id),
            actor=AuditActor("admin-1", "ADMIN"),
            reason="Documents approved",
        )

    audit.record.assert_not_called()
    db.commit.assert_not_called()


def test_audit_failure_rolls_back_verification_upgrade():
    service, db, audit, user = create_service()
    audit.record.side_effect = RuntimeError("Audit failure")

    with pytest.raises(RuntimeError, match="Audit failure"):
        service.upgrade_to_verified(
            user_id=__import__("uuid").UUID(user.id),
            actor=AuditActor("admin-1", "ADMIN"),
            reason="Documents approved",
        )

    db.commit.assert_not_called()
    db.rollback.assert_called_once()