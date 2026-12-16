from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.accounts_wallet.models import User
from app.shared.ports.audit_service import (
    AuditActor,
    AuditEntityRef,
    AuditService,
)


class UserNotFoundError(Exception):
    pass


class UserAlreadyVerifiedError(Exception):
    pass


class InvalidVerificationLevelError(Exception):
    pass


class VerificationService:
    def __init__(
        self,
        db: Session,
        audit_service: AuditService,
    ) -> None:
        self.db = db
        self.audit_service = audit_service

    def upgrade_to_verified(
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
            raise UserNotFoundError("User not found.")

        previous_level = (user.verification_level or "").strip()

        if previous_level.lower() == "verified":
            raise UserAlreadyVerifiedError(
                "User is already verified."
            )

        if previous_level.lower() != "basic":
            raise InvalidVerificationLevelError(
                "Only basic users can be upgraded."
            )

        try:
            user.verification_level = "verified"
            self.db.flush()

            self.audit_service.record(
                actor=actor,
                action="USER_VERIFICATION_UPGRADED",
                entity_ref=AuditEntityRef(
                    entity_type="USER",
                    entity_id=user_id,
                ),
                amount=None,
                reason=reason.strip(),
                metadata={
                    "before": {
                        "verification_level": previous_level,
                    },
                    "after": {
                        "verification_level": "verified",
                    },
                },
            )

            self.db.commit()
            self.db.refresh(user)

        except Exception:
            self.db.rollback()
            raise

        return user