# Financial Conventions – PayLink

## 1. Purpose

This document defines the standard rules for handling financial values across the PayLink system to ensure accuracy, consistency, and avoid floating-point precision errors.

## 2. Python Financial Values

- All financial amounts must use Python's `Decimal` type.
- Using `float` for financial calculations is strictly prohibited.
- Always create Decimal values from strings, not floating-point numbers.

**Correct:**
```python
from decimal import Decimal

amount = Decimal("352.50")
fee = Decimal("2.50")
total = amount + fee
```

**Incorrect:**
```python
amount = 352.50
total = Decimal(352.50)
```

## 3. Database Financial Values

- All monetary columns in SQL Server must use `DECIMAL(19,2)` or `NUMERIC(19,2)`.
- Both types provide the required precision and scale for PayLink financial values.
- Monetary values must never be stored using `FLOAT` or `REAL`.

## 4. JSON Serialization

- Financial values must be serialized as strings when stored in JSON or included in JSON metadata.
- Convert Decimal values to strings before serialization to preserve precision.

**Example:**
```python
metadata = {
    "amount": str(Decimal("352.50")),
    "currency": "EGP"
}
```

## 5. Financial Calculations

- All financial calculations must remain in Decimal format.
- Do not mix Decimal values with float values.
- Fees, commissions, wallet balances, holds, captures, releases, and refunds must follow these rules.
- Rounding must be explicit and consistent wherever required by business rules.

## 6. Wallet and Ledger

- The ledger is the single source of truth for wallet balances.
- Available and held balances must be calculated from ledger entries.
- Wallet balances must not be manually overwritten.
- Ledger entries must be append-only; existing financial entries must not be updated or deleted.

## 7. Enforcement

All team members must follow these conventions when implementing financial features, database models, APIs, and tests.

Any exception or change to these rules must be discussed and agreed upon by the team.