
import os
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class DummyBillerConfig:
    bill_amount: Decimal
    reference_prefix: str

    @classmethod
    def from_env(cls) -> "DummyBillerConfig":
        return cls(
            bill_amount=Decimal(
                os.getenv("DUMMY_CO_BILL_AMOUNT", "100.00")
            ),
            reference_prefix=os.getenv(
                "DUMMY_CO_REFERENCE_PREFIX",
                "DUMMY",
            ),
        )
