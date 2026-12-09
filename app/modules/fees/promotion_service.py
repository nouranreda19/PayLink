from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.biller_catalog.models import Biller, Promotion


class PromotionService:
    def __init__(self, db: Session):
        self.db = db

    def create_promotion(
        self,
        biller_id: UUID,
        name: str,
        start_date: date,
        end_date: date,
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
        self.db.commit()
        self.db.refresh(promotion)

        return promotion

    def list_promotions(self, biller_id: UUID) -> list[Promotion]:
        return (
            self.db.query(Promotion).filter(Promotion.biller_id == str(biller_id)).all()
        )

    def disable_promotion(self, promotion_id: UUID) -> Promotion:
        promotion = self.db.get(Promotion, str(promotion_id))

        if promotion is None:
            raise ValueError("Promotion not found")

        promotion.is_active = False

        self.db.commit()
        self.db.refresh(promotion)

        return promotion
