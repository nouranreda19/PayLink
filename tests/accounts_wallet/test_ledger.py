
from decimal import Decimal

from app.modules.accounts_wallet.domain.ledger import (
    LedgerEntry,
    calculate_balances,
)


def test_calculate_balances_uses_decimal_exactly():
    entries = [
        LedgerEntry(
            available_delta=Decimal("0.20"),
            held_delta=Decimal("0.00"),
        ),
        LedgerEntry(
            available_delta=Decimal("0.10"),
            held_delta=Decimal("0.00"),
        ),
    ]

    balances = calculate_balances(entries)

    assert balances.available == Decimal("0.30")
    assert balances.held == Decimal("0.00")

def test_calculate_balances_sums_available_and_held_deltas():
    entries = [
        LedgerEntry(
            available_delta=Decimal("0.20"),
            held_delta=Decimal("0.10"),
        ),
        LedgerEntry(
            available_delta=Decimal("0.10"),
            held_delta=Decimal("0.20"),
        ),
    ]

    balances = calculate_balances(entries)

    assert balances.available == Decimal("0.30")
    assert balances.held == Decimal("0.30")

def test_calculate_balances_returns_zero_for_empty_ledger():
    balances = calculate_balances([])

    assert balances.available == Decimal("0.00")
    assert balances.held == Decimal("0.00")