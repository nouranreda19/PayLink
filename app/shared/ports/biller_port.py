from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Any, Protocol


class BillerPayStatus(str, Enum):
    CONFIRMED = "CONFIRMED"   # ElectroCo / AquaCo sync success
    ACCEPTED = "ACCEPTED"     # TopUpNet async acceptance
    REFUSED = "REFUSED"       # Biller rejected payment
    TIMEOUT = "TIMEOUT"       # Live biller exceeded 10s timeout


@dataclass(frozen=True, slots=True)
class BillerInquiryResult:
    bill_amount: Decimal
    raw_response: dict[str, Any]


@dataclass(frozen=True, slots=True)
class BillerPayResult:
    status: BillerPayStatus
    biller_ref: str | None = None
    reason: str | None = None
    raw_response: dict[str, Any] | None = None


class BillerError(Exception):
    """Base exception for biller communication errors."""


class BillerTimeoutError(BillerError):
    """Raised when a live biller exceeds the configured timeout."""


class BillerUnavailableError(BillerError):
    """Raised when a biller returns an upstream error during inquiry."""


class BillerPort(Protocol):
    def inquire(
        self,
        biller_code: str,
        service_code: str,
        input_fields: dict[str, Any],
    ) -> BillerInquiryResult:
        """Query the biller for the due bill amount."""
        ...

    def pay(
        self,
        biller_code: str,
        service_code: str,
        payment_ref: str,
        amount: Decimal,
        input_fields: dict[str, Any],
    ) -> BillerPayResult:
        """Send a payment request to the biller."""
        ...

    def query_status(
        self,
        biller_code: str,
        payment_ref: str,
    ) -> BillerPayResult:
        """Re-query an Unknown payment's status at the biller."""
        ...