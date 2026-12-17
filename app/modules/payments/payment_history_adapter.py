from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.modules.payments.models import Payment
from app.modules.payments.state_machine import PaymentStatus
from app.shared.ports.payment_history_port import PaymentHistoryPort


class SqlAlchemyPaymentHistoryAdapter(PaymentHistoryPort):

    ELIGIBLE_STATES = (
        PaymentStatus.FUNDS_HELD.value,
        PaymentStatus.SENT_TO_BILLER.value,
        PaymentStatus.UNKNOWN.value,
        PaymentStatus.COMPLETED.value,
    )

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_total_amount(
        self,
        customer_id: UUID,
        start: datetime,
        end: datetime,
    ) -> Decimal:

        total = (
            self.db.query(
                func.coalesce(
                    func.sum(Payment.total_amount),
                    Decimal("0.00"),
                )
            )
            .filter(
                Payment.customer_id == str(customer_id),
                Payment.created_at >= start,
                Payment.created_at <= end,
                Payment.state.in_(self.ELIGIBLE_STATES),
            )
            .scalar()
        )

        return Decimal(str(total or Decimal("0.00")))

    def get_payment_count(
        self,
        customer_id: UUID,
        start: datetime,
        end: datetime,
    ) -> int:

        count = (
            self.db.query(func.count(Payment.id))
            .filter(
                Payment.customer_id == str(customer_id),
                Payment.created_at >= start,
                Payment.created_at <= end,
                Payment.state.in_(self.ELIGIBLE_STATES),
            )
            .scalar()
        )

        return count or 0