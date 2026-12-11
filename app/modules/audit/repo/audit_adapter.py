
from collections.abc import Mapping
from decimal import Decimal

from sqlalchemy.orm import Session

from app.modules.audit.repo.audit_repository import AuditRepository
from app.shared.clock import Clock
from app.shared.ports.audit_service import (
    AuditActor,
    AuditEntityRef,
)


class AuditAdapter:
    def __init__(self, db: Session, clock: Clock) -> None:
        self.repository = AuditRepository(db)
        self.clock = clock

    def record(
        self,
        actor: AuditActor,
        action: str,
        entity_ref: AuditEntityRef,
        amount: Decimal | None,
        reason: str,
        metadata: Mapping[str, object] | None = None,
    ) -> None:
        audit_metadata = dict(metadata) if metadata is not None else {}

        if amount is not None:
            audit_metadata["amount"] = str(amount)

        self.repository.add_audit_log(
            actor_id=actor.actor_id,
            actor_role=actor.actor_role,
            action=action,
            entity_type=entity_ref.entity_type,
            entity_id=entity_ref.entity_id,
            reason=reason,
            metadata=audit_metadata or None,
            created_at=self.clock.now(),
        )
