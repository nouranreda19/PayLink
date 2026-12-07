from decimal import Decimal
from typing import Protocol
from uuid import UUID


class FeePort(Protocol):
    def calculate_fee(
        self,
        biller_id: UUID,
        service_id: UUID,
        bill_amount: Decimal,
    ) -> Decimal:
        """Calculate service fee (applying strategy + active promotion)."""
        ...

    def calculate_commission(
        self,
        fee_amount: Decimal,
        is_agent: bool,
    ) -> Decimal:
        """Calculate agent commission from the actual charged fee."""
        ...