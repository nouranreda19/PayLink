# Pattern Note — Strategy

**Contributor:** Sama Hany | **Module:** Fees & Commissions | **Requirements:** FR-16, FR-17, FR-24

## 1. Problem and reason for the pattern

PayLink supports several service-fee algorithms: fixed fees, percentage fees with a minimum, and tiered fees. The calculation depends on the biller's configuration, not on the payment orchestration. Active promotions override the fee with zero; agent commission is based on the actual service fee.

Strategy separates each calculation into an interchangeable class behind a shared contract. It keeps monetary calculations independently testable and lets Payment Processing delegate fee calculations through FeePort rather than implement the algorithms itself.

## 2. Code before the common Strategy interface

The actual TDD green commit [7264eb7](https://github.com/nouranreda19/PayLink/commit/7264eb7fac563b331a2ac061578bfc839478a1bc) implemented the calculation classes independently. For example, its fixed-fee class was:

```python
class FixedFeeStrategy:
    def __init__(self, fixed_fee: Decimal):
        self.fixed_fee = fixed_fee

    def calculate(self, bill_amount: Decimal) -> Decimal:
        return self.fixed_fee
```

The percentage and tiered classes exposed the same method independently, but there was no explicit shared interface. The algorithms were already separate; the refactoring formalized their common contract rather than replacing an invented conditional implementation.

## 3. AI refactoring prompt and answer

**Reconstructed prompt intent (original chat wording was not recovered):**

> Act as a Python backend developer reviewing PayLink's fee calculations. Introduce a common Strategy interface for the fixed, percentage and tiered fee algorithms. Preserve the existing tests, Decimal calculations, ROUND_CEILING rounding and inclusive tier threshold. Keep fee behavior unchanged, avoid extra dependencies, and return a minimal refactoring.

**Recorded AI-assisted result:** The three commits are explicitly tagged ChatGPT-assisted. The initial implementation provided three independent classes. Commit [008fe85](https://github.com/nouranreda19/PayLink/commit/008fe85dfa6450a0e96224798a16c5fac7d033a7) added an abstract `FeeStrategy` with a required `calculate(Decimal) -> Decimal` method and made all three concrete classes inherit it. The existing algorithms were preserved.

## 4. Critique and final decision

- The initial AI-assisted implementation was functionally correct but lacked an explicit common strategy contract.
- Introducing a small abstract base class was sufficient. A larger framework or additional abstraction was unnecessary.
- Monetary arithmetic must stay in Decimal; percent fees must respect the configured minimum and ROUND_CEILING rule.
- The initial tier calculation supported two tiers. The later implementation supports configured tier ranges through `from_tiers`, rather than fixing the number of tiers to two.
- `FeeService` checks promotions and selects the applicable strategy. The promotion is a service-level zero-fee override, not a separate decorator implementation.
- Commission reads `AGENT_COMMISSION_RATE` from the environment (default 0.40), not from the runtime `SystemConfig` table; a zero service fee produces zero commission. The payment workflow credits commission only on completion.

The final service uses conditional selection rather than an injected strategy or registry. Adding a new fee type requires editing that selection logic; the pattern localizes algorithm changes but does not eliminate all modifications. `TieredFeeStrategy.from_tiers` currently constructs an instance using placeholder values and replaces its tier collection; a direct range-based constructor could simplify that implementation.

## 5. Final code and participants

Current source: `app/modules/fees/strategies.py` (excerpts).

```python
class FeeStrategy(ABC):
    @abstractmethod
    def calculate(self, bill_amount: Decimal) -> Decimal:
        pass


class FixedFeeStrategy(FeeStrategy):
    def __init__(self, fixed_fee: Decimal):
        self.fixed_fee = fixed_fee

    def calculate(self, bill_amount: Decimal) -> Decimal:
        return self.fixed_fee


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

`TieredFeeStrategy(FeeStrategy)` iterates the configured minimum/maximum ranges and returns the matching fee, raising a `ValueError` if no tier matches. This error branch was not executed in the recorded Fees coverage run. `FeeService` is the strategy's coordinating context: it obtains the biller configuration, validates the service, checks promotions, chooses a concrete strategy and invokes `calculate`. Payment Processing uses the separate `FeePort`.

The coordinating context (excerpt from `FeeService.calculate_fee` in `app/modules/fees/service.py`) selects a concrete strategy after catalog validation and the promotion check:

```python
if biller.fee_type == "fixed":
    strategy = FixedFeeStrategy(biller.fixed_fee)
    return strategy.calculate(bill_amount)

if biller.fee_type == "percentage":
    strategy = PercentageFeeStrategy(
        biller.percentage_rate,
        biller.min_fee,
    )
    return strategy.calculate(bill_amount)

if biller.fee_type == "tiered":
    return self.calculate_tiered_fee(
        biller_id, bill_amount
    )

raise ValueError("Unsupported fee type")
```

The tiered path constructs a `TieredFeeStrategy` from configured ranges in `calculate_tiered_fee`. The promotion override returns zero before selection.

| Participant | Repository location |
|---|---|
| Strategy interface and concrete algorithms | `app/modules/fees/strategies.py` |
| Context/strategy selection, promotions and commission | `app/modules/fees/service.py` |
| Payment-facing contract | `app/shared/ports/fee_port.py` |
| Unit and integration tests | `tests/test_fees/`; `tests/payments/test_commission_integration.py` |

## 6. Verified TDD evidence

The AI-assisted documentation review inspected the historical source and diff of each commit in the PayLink repository. During that review, ChatGPT replayed the original seven test functions on all three historical source snapshots on 2026-12-16 using Python directly (not pytest). This is retrospective replay evidence, not the original terminal logs of the commits.

| Stage | Commit and change | Replayed result |
|---|---|---|
| RED | [461ba4a](https://github.com/nouranreda19/PayLink/commit/461ba4a74e6b60065fad9d525210e4b806719f66): adds seven fee tests and calculation stubs that raise `NotImplementedError`. | 7 failed |
| GREEN | [7264eb7](https://github.com/nouranreda19/PayLink/commit/7264eb7fac563b331a2ac061578bfc839478a1bc): implements the three calculations. | 7 passed |
| REFACTOR | [008fe85](https://github.com/nouranreda19/PayLink/commit/008fe85dfa6450a0e96224798a16c5fac7d033a7): extracts the shared Strategy interface. | 7 passed |

The seven tests cover electricity and water fixed fees, mobile percentage and minimum fees, ceiling rounding, and the inclusive 200.00 EGP tier boundary (200.00 versus 200.01).

Further commits include `f216aa1` (promotion/service logic, implementation and tests introduced together rather than a separate Red–Green–Refactor sequence), `e19f357` (environment-configured commission) and `c49938c` (fee management APIs). On 2026-12-16, the SQL Server-backed local regression suite run reported 586 passing tests; Fees module statement coverage was **96.1% (246/256)** for `app/modules/fees`, including routers and schemas. See `tests/test_fees/test_fees.py` and `tests/test_fees/test_fee_service.py` for executable tests.

### Final verification

The SQL Server-backed GitHub Actions run reported **586 passed, 3 warnings**, **90.05% domain-logic statement coverage** (required threshold: 70.1%), successful Ruff checks and a successful Docker image build. No tests were skipped in that run. See [CI run 49877056176](https://github.com/nouranreda19/PayLink/actions/runs/49877056176). This domain coverage is not whole-application coverage.

