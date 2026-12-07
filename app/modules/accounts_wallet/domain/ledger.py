
from dataclasses import dataclass
from decimal import Decimal

from app.shared.ports.wallet_port import WalletBalances


@dataclass(frozen=True)
class LedgerEntry:
    available_delta: Decimal
    hold_delta: Decimal


def calculate_balances(entries: list[LedgerEntry]) -> WalletBalances:
    available = sum(
        (entry.available_delta for entry in entries),
        Decimal("0.00"),
    )
    held = sum(
        (entry.hold_delta for entry in entries),
        Decimal("0.00"),
    )

    return WalletBalances(
        available=available,
        held=held,
    )
