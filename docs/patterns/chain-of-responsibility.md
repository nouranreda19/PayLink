
# Pattern Note — Chain of Responsibility

**Contributor:** Sama Hany
**Module:** Fraud Checks
**Requirements:** FR-18, FR-19, FR-21, FR-24

## 1. Problem

Before processing a payment, PayLink must perform several
fraud checks:

- Check whether the customer account is blocked.
- Validate minimum and maximum payment amounts.
- Validate the customer's daily payment limit.
- Check payment velocity.

If any check fails, the payment must be rejected immediately
without holding wallet funds.

Chain of Responsibility separates these checks into independent
rules executed in a defined order. Each rule can reject the
payment with a specific reason.

## 2. Code Before Refactoring

Initially, ConfigFraudAdapter.check() contained multiple
conditional checks, database queries and account-blocking
logic inside a single method.

Example from the code before commit `244e275`:

```python
if total_amount < config.min_single_payment:
    return FraudCheckResult(
        passed=False,
        reason=f"Payment amount {total_amount} is below minimum limit {config.min_single_payment}.",
    )

if total_amount > config.max_single_payment:
    return FraudCheckResult(
        passed=False,
        reason=f"Payment amount {total_amount} exceeds maximum limit {config.max_single_payment}.",
    )
```

Adding or modifying a fraud rule required changing this
central method, making it harder to maintain and test.

## 3. AI Prompt and Answer

**Reconstructed prompt intent:**

> Review PayLink's fraud checks and separate them using
> the Chain of Responsibility Pattern. Preserve configurable
> limits, Cairo day boundaries, existing payment states and
> rejection reasons. Execute the rules in order and stop
> immediately when a rule fails. Keep the FraudPort contract
> and avoid unnecessary dependencies.

**Recorded implementation:**

Commit `244e275` introduced independent fraud rules,
FraudContext and FraudChain together with their tests.

The later ChatGPT-assisted commit `807f84d` introduced
PaymentHistoryPort and SqlAlchemyPaymentHistoryAdapter
to separate payment-history queries from fraud evaluation.

The first commit is not explicitly AI-tagged, so its exact
AI authorship is not inferred.

## 4. Critique and Final Decision

Separating the fraud checks improves maintainability,
testability and clarity.

The final implementation:

- Uses a common FraudRule contract.
- Executes rules in a defined order.
- Stops at the first failed rule.
- Reads payment limits from system configuration.
- Uses Cairo calendar days for daily limits.
- Counts eligible payments only.
- Uses a configurable velocity window and block duration.
- Separates payment-history access through PaymentHistoryPort.
- Flushes account changes without independently committing
  the payment transaction.

Payment history includes FundsHeld, SentToBiller, Unknown
and Completed payments. Initiated, Rejected, Failed and
Refunded payments are excluded.

Under the default configuration, the fifth eligible payment
within 60 seconds is allowed, while the sixth is rejected
and the account is blocked for 10 minutes.

A remaining trade-off is that payment-history data is loaded
before the chain executes, even when an early rule fails.
Adding a new rule may require registering it in the chain.

## 5. Final Implementation

The common handler contract:

```python
class FraudRule(Protocol):

    def check(self, context: FraudContext) -> FraudCheckResult:
        ...
```

The chain implementation:

```python
class FraudChain:

    def __init__(self, rules: list[FraudRule]) -> None:
        self.rules = rules

    def check(self, context: FraudContext) -> FraudCheckResult:

        for rule in self.rules:
            result = rule.check(context)

            if not result.passed:
                return result

        return FraudCheckResult(passed=True)
```

The chain is configured inside ConfigFraudAdapter:

```python
self.chain = FraudChain([
    BlockedAccountRule(),
    SingleAmountRule(),
    DailyLimitRule(),
    VelocityRule(),
])
```

ConfigFraudAdapter prepares FraudContext using customer
information, system configuration, the current time and
payment history.

The chain evaluates the rules before Payment Processing
attempts to hold wallet funds.

## 6. Pattern Participants

| Participant | Implementation |
|---|---|
| Handler contract | FraudRule |
| Concrete Handler | BlockedAccountRule |
| Concrete Handler | SingleAmountRule |
| Concrete Handler | DailyLimitRule |
| Concrete Handler | VelocityRule |
| Chain orchestrator | FraudChain |
| Shared context | FraudContext |
| Integration adapter | ConfigFraudAdapter |
| Payment-facing contract | FraudPort |
| History contract | PaymentHistoryPort |

Source files:

- `app/modules/fraud/chain.py`
- `app/modules/fraud/rules.py`
- `app/modules/fraud/context.py`
- `app/modules/payments/fraud_adapter.py`
- `app/modules/payments/payment_history_adapter.py`
- `app/shared/ports/payment_history_port.py`
- `app/shared/ports/fraud_port.py`

## 7. Testing and Refactoring Evidence

| Commit | Description |
|---|---|
| 244e275 | Implement fraud chain and rule tests |
| 807f84d | Extract PaymentHistoryPort and its SQL adapter |

The chain and its initial tests were introduced together.
This history is not presented as a separate
Red-Green-Refactor TDD sequence.

Automated tests verify:

- Rule execution order.
- Stopping at the first failed rule.
- Minimum and maximum payment amounts.
- Basic and verified daily limits.
- Cairo calendar day boundaries.
- Eligible payment states.
- Velocity limits and temporary account blocking.
- Automatic expiration of temporary blocks.
- Payment-history aggregation and dependency injection.

Test directory: `tests/test_fraud/`

## 8. Final Verification

Final local verification on 17 December 2026:

- Project tests: 617 passed.
- Fraud module statement coverage: 100% (76/76 statements).
- Ruff: All checks passed.

The coverage percentage applies to app/modules/fraud,
not the entire Payment Processing module.

Chain of Responsibility makes fraud checks independently
testable and easier to extend without modifying payment
orchestration.
