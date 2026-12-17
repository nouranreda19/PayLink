
# Pattern Note — Strategy

**Contributor:** Sama Hany
**Module:** Fees & Commissions
**Requirements:** FR-16, FR-17, FR-24

## 1. Problem

PayLink supports different fee calculation algorithms:

- Fixed fees for electricity and water bills.
- Percentage fees with a minimum fee for mobile top-ups.
- Tiered fees for internet bills.

Each biller uses a different calculation algorithm.
Strategy separates these algorithms into independent classes,
making them reusable, testable and easier to maintain.

## 2. Code Before Refactoring

Initially, each fee calculation class implemented its own
calculate method without an explicit common interface.

Example from commit `7264eb7`:

```python
class FixedFeeStrategy:
    def __init__(self, fixed_fee: Decimal):
        self.fixed_fee = fixed_fee

    def calculate(self, bill_amount: Decimal) -> Decimal:
        return self.fixed_fee
```

Although the algorithms were already separated, they did not
share an explicit Strategy contract.

## 3. AI Prompt and Answer

**Reconstructed prompt intent:**

> Review PayLink's fee calculation classes and introduce a
> common Strategy interface for fixed, percentage and tiered
> fee algorithms. Preserve Decimal arithmetic, rounding rules,
> fee behavior and existing tests.

**AI-assisted answer:**

Introduce an abstract FeeStrategy class with a common calculate
method and make the three fee strategies inherit from it.

The refactoring is recorded in the ChatGPT-assisted commit
`008fe85`.

## 4. Critique and Final Decision

The common abstract interface was accepted because it provides
a consistent contract without unnecessary complexity.

The final implementation also:

- Preserves exact Decimal arithmetic.
- Applies the minimum percentage fee and ROUND_CEILING.
- Supports configurable fee tiers.
- Applies active promotions as a zero-fee override.
- Calculates agent commission using a configured rate,
  with 40% as the default.

Promotions and commission are handled by FeeService, rather
than being separate fee strategies.

Adding a new fee algorithm may still require updating the
strategy selection logic in FeeService.

## 5. Final Implementation

The common Strategy interface:

```python
class FeeStrategy(ABC):
    @abstractmethod
    def calculate(self, bill_amount: Decimal) -> Decimal:
        pass
```

Fixed Fee Strategy:

```python
class FixedFeeStrategy(FeeStrategy):
    def __init__(self, fixed_fee: Decimal):
        self.fixed_fee = fixed_fee

    def calculate(self, bill_amount: Decimal) -> Decimal:
        return self.fixed_fee
```

Percentage Fee Strategy:

```python
class PercentageFeeStrategy(FeeStrategy):
    def __init__(self, rate: Decimal, min_fee: Decimal):
        self.rate = rate
        self.min_fee = min_fee

    def calculate(self, bill_amount: Decimal) -> Decimal:
        fee = bill_amount * self.rate
        fee = max(fee, self.min_fee)

        return fee.quantize(
            Decimal("0.01"),
            rounding=ROUND_CEILING,
        )
```

TieredFeeStrategy selects the appropriate fee from configured
amount ranges.

FeeService acts as the context. It validates the biller and
service, checks active promotions, selects the appropriate
strategy and calls its calculate method.

Payment Processing accesses fee calculation through FeePort.

## 6. Pattern Participants

| Participant | Implementation |
|---|---|
| Strategy | FeeStrategy |
| Concrete Strategy | FixedFeeStrategy |
| Concrete Strategy | PercentageFeeStrategy |
| Concrete Strategy | TieredFeeStrategy |
| Context | FeeService |
| Payment-facing contract | FeePort |

Source files:

- `app/modules/fees/strategies.py`
- `app/modules/fees/service.py`
- `app/shared/ports/fee_port.py`

## 7. TDD Evidence

The fee strategies were developed using the
Red-Green-Refactor cycle.

| Stage | Commit | Description | Result |
|---|---|---|---|
| RED | 461ba4a | Add failing fee strategy tests | 7 failed |
| GREEN | 7264eb7 | Implement the fee calculations | 7 passed |
| REFACTOR | 008fe85 | Introduce the common Strategy interface | 7 passed |

The results were verified through a retrospective replay of
the original seven test functions on the historical source
snapshots on 16 December 2026, rather than original terminal logs.

The tests cover:

- Fixed electricity and water fees.
- Percentage mobile fees.
- Minimum percentage fees.
- Rounding to the next piaster.
- Internet fee tier boundaries.

Test files:

- `tests/test_fees/test_fees.py`
- `tests/test_fees/test_fee_service.py`
- `tests/payments/test_commission_integration.py`

## 8. Final Verification

Final local verification on 17 December 2026:

- Project tests: 617 passed.
- Fees & Commissions statement coverage: 96.1%.
- Ruff: All checks passed.

The Strategy Pattern improves modifiability by separating
fee calculation algorithms from payment orchestration.
