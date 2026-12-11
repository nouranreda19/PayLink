
from decimal import Decimal

from app.shared.ports.top_up_port import (
    TopUpMethod,
    TopUpPort,
    TopUpResult,
    TopUpStatus,
)


class SimulatedTopUpAdapter(TopUpPort):
    """Simulates card and agent cash top-up operations."""

    def __init__(self, *, should_succeed: bool = True) -> None:
        self.should_succeed = should_succeed

    def process_top_up(
        self,
        method: TopUpMethod,
        amount: Decimal,
    ) -> TopUpResult:
        if not amount.is_finite() or amount <= Decimal("0.00"):
            return TopUpResult(
                status=TopUpStatus.FAILED,
                reason="Top-up amount must be positive.",
            )

        if not self.should_succeed:
            return TopUpResult(
                status=TopUpStatus.FAILED,
                reason="Simulated top-up payment failed.",
            )

        return TopUpResult(status=TopUpStatus.SUCCESS)
