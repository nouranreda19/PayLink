from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.biller_catalog.models import Biller, Promotion
from app.shared.ports.audit_service import (
    AuditActor,
    AuditEntityRef,
    AuditService,
)


class PromotionService:
    def __init__(
        self,
        db: Session,
        audit_service: AuditService | None = None,
    ):
        self.db = db
        self.audit_service = audit_service

    def _snapshot(
        self,
        promotion: Promotion,
    ) -> dict[str, object]:
        return {
            "id": str(promotion.id),
            "biller_id": str(promotion.biller_id),
            "name": promotion.name,
            "start_date": promotion.start_date.isoformat(),
            "end_date": promotion.end_date.isoformat(),
            "is_active": promotion.is_active,
        }

    def _save_with_audit(
        self,
        promotion: Promotion,
        actor: AuditActor | None,
        action: str,
        before: dict[str, object] | None = None,
    ) -> None:
        try:
            self.db.flush()

            if actor is not None:
                if self.audit_service is None:
                    raise RuntimeError(
                        "Audit service is not configured"
                    )

                self.audit_service.record(
                    actor=actor,
                    action=action,
                    entity_ref=AuditEntityRef(
                        entity_type="PROMOTION",
                        entity_id=UUID(str(promotion.id)),
                    ),
                    amount=None,
                    reason="Promotion updated",
                    metadata={
                        "before": before,
                        "after": self._snapshot(promotion),
                    },
                )

            self.db.commit()

        except Exception:
            self.db.rollback()
            raise

        self.db.refresh(promotion)

    def create_promotion(
        self,
        biller_id: UUID,
        name: str,
        start_date: date,
        end_date: date,
        actor: AuditActor | None = None,
    ) -> Promotion:
        biller = self.db.get(Biller, str(biller_id))

        if biller is None or not biller.is_active:
            raise ValueError("Biller is not available")

        if not name.strip() or len(name) > 100:
            raise ValueError("Invalid promotion name")

        if start_date > end_date:
            raise ValueError("Invalid promotion dates")

        promotion = Promotion(
            biller_id=str(biller_id),
            name=name.strip(),
            start_date=start_date,
            end_date=end_date,
            is_active=True,
        )

        self.db.add(promotion)

        self._save_with_audit(
            promotion=promotion,
            actor=actor,
            action="CREATE_PROMOTION",
        )

        return promotion

    def list_promotions(
        self,
        biller_id: UUID,
    ) -> list[Promotion]:
        return (
            self.db.query(Promotion)
            .filter(Promotion.biller_id == str(biller_id))
            .all()
        )

    def disable_promotion(
        self,
        promotion_id: UUID,
        actor: AuditActor | None = None,
    ) -> Promotion:
        promotion = self.db.get(
            Promotion,
            str(promotion_id),
        )

        if promotion is None:
            raise ValueError("Promotion not found")

        before = self._snapshot(promotion)

        promotion.is_active = False

        self._save_with_audit(
            promotion=promotion,
            actor=actor,
            action="DISABLE_PROMOTION",
            before=before,
        )

        return promotion