from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.accounts_wallet.models import User
from app.shared.ports.audit_service import (
    AuditActor,
    AuditEntityRef,
    AuditService,
)


class AccountNotFoundError(Exception):
    pass


class AccountAlreadyBlockedError(Exception):
    pass


class AccountNotBlockedError(Exception):
    pass


class InvalidAccountStatusError(Exception):
    pass


class AccountBlockService:
    def __init__(
        self,
        db: Session,
        audit_service: AuditService,
    ) -> None:
        self.db = db
        self.audit_service = audit_service

    def block_account(
        self,
        user_id: UUID,
        actor: AuditActor,
        reason: str,
    ) -> User:
        user = (
            self.db.query(User)
            .filter(User.id == str(user_id))
            .first()
        )

        if user is None:
            raise AccountNotFoundError("User not found.")

        current_status = (user.status or "").upper()

        if current_status == "BLOCKED":
            raise AccountAlreadyBlockedError(
                "Account is already blocked."
            )

        if current_status != "ACTIVE":
            raise InvalidAccountStatusError(
                "Only active accounts can be blocked."
            )

        reason = reason.strip()

        try:
            user.status = "BLOCKED"

            # None identifies a manual Support block.
            user.blocked_until = None
            user.block_reason = reason

            self.db.flush()

            self.audit_service.record(
                actor=actor,
                action="ACCOUNT_BLOCKED",
                entity_ref=AuditEntityRef(
                    entity_type="USER",
                    entity_id=user_id,
                ),
                amount=None,
                reason=reason,
                metadata={
                    "before": {
                        "status": current_status,
                    },
                    "after": {
                        "status": "BLOCKED",
                        "blocked_until": None,
                        "block_reason": reason,
                        "block_source": "SUPPORT",
                    },
                },
            )

            self.db.commit()
            self.db.refresh(user)

        except Exception:
            self.db.rollback()
            raise

        return user

    def unblock_account(
        self,
        user_id: UUID,
        actor: AuditActor,
        reason: str,
    ) -> User:
        user = (
            self.db.query(User)
            .filter(User.id == str(user_id))
            .first()
        )

        if user is None:
            raise AccountNotFoundError("User not found.")

        current_status = (user.status or "").upper()

        if current_status != "BLOCKED":
            raise AccountNotBlockedError(
                "Account is not blocked."
            )

        previous_reason = user.block_reason
        previous_blocked_until = user.blocked_until
        reason = reason.strip()

        try:
            user.status = "ACTIVE"
            user.blocked_until = None
            user.block_reason = None

            self.db.flush()

            self.audit_service.record(
                actor=actor,
                action="ACCOUNT_UNBLOCKED",
                entity_ref=AuditEntityRef(
                    entity_type="USER",
                    entity_id=user_id,
                ),
                amount=None,
                reason=reason,
                metadata={
                    "before": {
                        "status": current_status,
                        "blocked_until": (
                            previous_blocked_until.isoformat()
                            if previous_blocked_until
                            else None
                        ),
                        "block_reason": previous_reason,
                    },
                    "after": {
                        "status": "ACTIVE",
                        "blocked_until": None,
                        "block_reason": None,
                    },
                },
            )

            self.db.commit()
            self.db.refresh(user)

        except Exception:
            self.db.rollback()
            raise

        return user