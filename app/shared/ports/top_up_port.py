
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Protocol


class TopUpMethod(str, Enum):
    CARD = "CARD"
    AGENT_CASH = "AGENT_CASH"


class TopUpStatus(str, Enum):
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


@dataclass(frozen=True, slots=True)
class TopUpResult:
    status: TopUpStatus
    reason: str | None = None


class TopUpPort(Protocol):
    def process_top_up(
        self,
        method: TopUpMethod,
        amount: Decimal,
    ) -> TopUpResult:
        """Process a simulated card or agent cash top-up."""
        ...
