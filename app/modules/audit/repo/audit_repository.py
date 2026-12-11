from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.audit.models import AuditLog


class AuditRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def add_audit_log(
        self,
        actor_id: str,
        actor_role: str,
        action: str,
        entity_type: str,
        entity_id: UUID,
        reason: str,
        metadata: dict[str, Any] | None,
        created_at: datetime,
    ) -> AuditLog:
        audit_log = AuditLog(
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id),
            reason=reason,
            metadata_json=metadata,
            created_at=created_at,
        )

        self.db.add(audit_log)
        self.db.flush()

        return audit_log
