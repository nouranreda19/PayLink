from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.shared.clock import Clock
from app.shared.ports.audit_service import (
    AuditActor,
    AuditEntityRef,
    AuditService,
)
from app.shared.ports.top_up_port import (
    TopUpMethod,
    TopUpPort,
    TopUpResult,
    TopUpStatus,
)
from app.shared.ports.wallet_port import WalletPort


class TopUpService:
    def __init__(
        self,
        db: Session,
        clock: Clock,
        top_up_port: TopUpPort,
        wallet_port: WalletPort,
        audit_service: AuditService,
    ) -> None:
        self.db = db
        self.clock = clock
        self.top_up_port = top_up_port
        self.wallet_port = wallet_port
        self.audit_service = audit_service

    def top_up(
        self,
        wallet_id: UUID,
        amount: Decimal,
        method: TopUpMethod,
        actor: AuditActor,
    ) -> TopUpResult:
        result = self.top_up_port.process_top_up(method, amount)

        if result.status == TopUpStatus.FAILED:
            return result

        reason = f"Wallet top-up via {method.value}"

        try:
            self.wallet_port.credit(
                wallet_id=wallet_id,
                amount=amount,
                reason=reason,
                entry_type="TOP_UP",
                actor=actor,
            )

            self.audit_service.record(
                actor=actor,
                action="WALLET_TOP_UP",
                entity_ref=AuditEntityRef(
                    entity_type="WALLET",
                    entity_id=wallet_id,
                ),
                amount=amount,
                reason=reason,
                metadata={
                    "method": method.value,
                    "status": result.status.value,
                },
            )

            self.db.commit()

        except Exception:
            self.db.rollback()
            raise

        return result