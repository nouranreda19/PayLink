
from dataclasses import dataclass
from decimal import Decimal

from app.shared.ports.wallet_port import WalletBalances


@dataclass(frozen=True)
class LedgerEntry:
    available_delta: Decimal
    hold_delta: Decimal


def calculate_balances(entries: list[LedgerEntry]) -> WalletBalances:
    available = Decimal("0.00")
    held = Decimal("0.00")

    for entry in entries:
        available += entry.available_delta
        held += entry.hold_delta

    return WalletBalances(
        available=available,
        held=held,
    )
