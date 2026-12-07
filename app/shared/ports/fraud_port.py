from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class FraudCheckResult:
    passed: bool
    reason: str | None = None


class FraudPort(Protocol):
    def check(
        self,
        customer_id: UUID,
        total_amount: Decimal,
    ) -> FraudCheckResult:
        """Run the fraud check chain (blocked, single limit, daily limit, velocity)."""
        ...