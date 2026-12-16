
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.biller_catalog.models import Biller
from app.modules.payments.models import Payment, PaymentStateHistory


class DailyTotalsRepository:
    def __init__(self, db: Session):
        self.db = db

    def _get_payment_ids(
        self,
        state: str,
        start: datetime,
        end: datetime,
    ):
        return (
            select(PaymentStateHistory.payment_id)
            .where(PaymentStateHistory.to_state == state)
            .group_by(PaymentStateHistory.payment_id)
            .having(
                func.min(PaymentStateHistory.changed_at) >= start,
                func.min(PaymentStateHistory.changed_at) < end,
            )
        )

    def get_completed_totals(
        self,
        start: datetime,
        end: datetime,
    ) -> dict:
        completed_ids = self._get_payment_ids(
            "Completed",
            start,
            end,
        )

        result = (
            self.db.query(
                func.count(Payment.id),
                func.sum(Payment.bill_amount),
                func.sum(Payment.service_fee),
                func.sum(Payment.agent_commission),
            )
            .filter(
                Payment.id.in_(completed_ids),
                Payment.state == "Completed",
            )
            .one()
        )

        return {
            "payment_count": result[0],
            "payment_amount": result[1] or Decimal("0.00"),
            "fees_earned": result[2] or Decimal("0.00"),
            "commissions_paid": result[3] or Decimal("0.00"),
        }

    def get_failures_by_biller(
        self,
        start: datetime,
        end: datetime,
    ) -> list[dict]:
        failed_ids = self._get_payment_ids(
            "Failed",
            start,
            end,
        )

        results = (
            self.db.query(
                Biller.id,
                Biller.code,
                Biller.name,
                func.count(Payment.id),
            )
            .join(
                Payment,
                Payment.biller_id == Biller.id,
            )
            .filter(Payment.id.in_(failed_ids))
            .group_by(
                Biller.id,
                Biller.code,
                Biller.name,
            )
            .order_by(Biller.code)
            .all()
        )

        return [
            {
                "biller_id": row[0],
                "biller_code": row[1],
                "biller_name": row[2],
                "failure_count": row[3],
            }
            for row in results
        ]
