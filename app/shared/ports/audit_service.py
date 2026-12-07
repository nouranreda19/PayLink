from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class AuditActor:
    actor_id: str
    actor_role: str


@dataclass(frozen=True, slots=True)
class AuditEntityRef:
    entity_type: str
    entity_id: UUID


class AuditService(Protocol):

    def record(
        self,
        actor: AuditActor,
        action: str,
        entity_ref: AuditEntityRef,
        amount: Decimal | None,
        reason: str,
        metadata: Mapping[str, object] | None = None,
    ) -> None:
        """
        Record a financial movement or administrative action.

        The actor identifies who performed the action.
        The entity reference identifies the affected entity.
        The amount, when present, is stored in metadata_json
        as an exact decimal string.
        """
        ...
