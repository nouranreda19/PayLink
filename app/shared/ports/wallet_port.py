from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from app.shared.ports.audit_service import AuditActor


@dataclass(frozen=True, slots=True)
class WalletBalances:
    """Calculated wallet balances based on ledger entries."""

    available: Decimal
    held: Decimal


class WalletError(Exception):
    """Base exception for wallet-related errors."""


class WalletNotFoundError(WalletError):
    """Raised when the requested wallet does not exist."""


class InsufficientFundsError(WalletError):
    """Raised when the wallet has insufficient available funds."""


class HoldNotFoundError(WalletError):
    """Raised when no active hold exists for the payment reference."""


class HoldAlreadyFinalizedError(WalletError):
    """Raised when a hold has already been captured or released."""


class WalletPort(Protocol):
    def hold(
        self,
        wallet_id: UUID,
        amount: Decimal,
        payment_ref: str,
        *,
        actor: AuditActor,
    ) -> None:
        """Reserve available funds for a payment."""
        ...

    def capture(
        self,
        wallet_id: UUID,
        payment_ref: str,
        *,
        actor: AuditActor,
    ) -> None:
        """Finalize an existing hold."""
        ...

    def release(
        self,
        wallet_id: UUID,
        payment_ref: str,
        reason: str,
        *,
        actor: AuditActor,
    ) -> None:
        """Release held funds back to the available balance."""
        ...

    def credit(
        self,
        wallet_id: UUID,
        amount: Decimal,
        reason: str,
        payment_ref: str | None = None,
        *,
        entry_type: str,
        actor: AuditActor,
    ) -> None:
        """Add funds using an explicitly classified ledger entry."""
        ...

    def get_balances(
        self,
        wallet_id: UUID,
    ) -> WalletBalances:
        """Calculate available and held balances from ledger entries."""
        ...