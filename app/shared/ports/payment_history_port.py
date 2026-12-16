from abc import ABC, abstractmethod
from datetime import datetime
from decimal import Decimal
from uuid import UUID


class PaymentHistoryPort(ABC):

    @abstractmethod
    def get_total_amount(
        self,
        customer_id: UUID,
        start: datetime,
        end: datetime,
    ) -> Decimal:
        ...

    @abstractmethod
    def get_payment_count(
        self,
        customer_id: UUID,
        start: datetime,
        end: datetime,
    ) -> int:
        ...