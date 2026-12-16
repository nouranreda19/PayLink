# Pattern Note — Chain of Responsibility

**Contributor:** Sama Hany | **Module:** Fraud Checks | **Requirements:** FR-18, FR-19, FR-21, FR-24

## 1. Problem and reason for the pattern

A payment must pass a sequence of fraud checks before the wallet holds funds: blocked-account status, single-payment limits, daily limit and velocity limit. Each rule can reject a request with a specific reason. The first rejection should stop the remaining checks.

Chain of Responsibility separates the rules into handlers with a common contract. It makes rule ordering explicit, allows independent tests and keeps the Payment Service dependent on `FraudPort` rather than individual fraud rules.

## 2. Actual code before the chain

Before [244e275](https://github.com/nouranreda19/PayLink/commit/244e275d7fbfa08898bc8e64c7f1f880e3eb4661), `ConfigFraudAdapter.check()` in `app/modules/payments/fraud_adapter.py` contained sequential conditional checks, SQL history calculations and the velocity-blocking side effects within a single method. The following is an actual excerpt of the removed code from that commit's diff:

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

The original method also checked blocked status, computed daily spending and recent payment counts, returned failure reasons and committed a velocity block directly. Adding or changing rules required editing this central method.

## 3. AI refactoring prompt and answer

**Reconstructed prompt intent (original chat wording was not recovered):**

> Act as a Python backend developer reviewing PayLink's fraud checks. Separate the existing conditional checks into a Chain of Responsibility ordered by blocked account, single amount, daily limit and velocity. Preserve configurable limits, exact Decimal arithmetic and failure reasons. Use Cairo day boundaries and a controllable Clock, count eligible payment states only, and stop at the first failed rule. Keep the FraudPort contract, avoid internal commits, and test rules, ordering and short-circuit behavior. Separate payment history behind a port if needed.

**Recorded result:** Commit `244e275` introduced `FraudRule`, `FraudContext`, four concrete rules, `FraudChain` and corresponding tests. The explicitly ChatGPT-assisted commit [807f84d](https://github.com/nouranreda19/PayLink/commit/807f84d049522ca6990056da5d75411039c4a808) later extracted `PaymentHistoryPort` and `SqlAlchemyPaymentHistoryAdapter` so the chain's input data is supplied through a replaceable contract. The first commit is not explicitly AI-tagged, so its exact AI authorship is not inferred.

## 4. Critique and final decision

- The original central method mixed validation rules, persistence queries, account mutation and transaction control. Separate rules improve readability, ordering and testability.
- The initial extracted chain still prepared history using direct SQLAlchemy queries in `ConfigFraudAdapter`. The later AI-assisted refactor moved those calculations to a payment-history adapter without changing the public `FraudPort` interface.
- The chain uses a shared context and stops on the first failure. Rules receive configuration rather than hardcoding limits. The velocity rule updates the user's block fields, and the adapter flushes changes instead of committing independently of payment orchestration.
- Daily limits use Cairo local midnight converted to UTC. History includes FundsHeld, SentToBiller, Unknown and Completed payments, excluding Initiated, Rejected, Failed and Refunded. The fifth eligible payment in the configured window is permitted; the sixth triggers blocking under the default limit.
- The history adapter tests verify the amount/count filters and dependency injection. During integration, imported pytest fixture lint errors (F401/F811 and I001) were corrected without removing the fixture or changing the business behavior; final Ruff passed.
- A remaining trade-off is that the adapter gathers both history values before the chain executes, even if the first rule rejects the request. The chain short-circuits evaluation, not all database reads. Adding a new rule may require registering it in the chain and extending the context if it needs new data.

## 5. Final code and participants

Current source: `app/modules/fraud/rules.py` and `app/modules/fraud/chain.py` (actual excerpts):

```python
class FraudRule(Protocol):

    def check(self, context: FraudContext) -> FraudCheckResult:
        ...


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

The actual chain is assembled in `ConfigFraudAdapter.__init__()`:

```python
self.chain = FraudChain([
    BlockedAccountRule(),
    SingleAmountRule(),
    DailyLimitRule(),
    VelocityRule(),
])
```

The adapter loads the customer/configuration, obtains the total and count from `PaymentHistoryPort`, assembles the context, invokes `chain.check(context)` and flushes the account changes. Payment Processing checks the result before attempting a wallet hold.

| Participant | Repository location |
|---|---|
| Handler contract and concrete checks | `app/modules/fraud/rules.py` |
| Chain orchestrator | `app/modules/fraud/chain.py` |
| Shared rule context | `app/modules/fraud/context.py` |
| Integration adapter | `app/modules/payments/fraud_adapter.py` |
| History contract and SQL adapter | `app/shared/ports/payment_history_port.py`; `app/modules/payments/payment_history_adapter.py` |
| Payment-facing contract | `app/shared/ports/fraud_port.py` |
| Tests | `tests/test_fraud/` |

## 6. Verification

- `test_chain_stops_when_rule_fails` checks that subsequent rules are not invoked.
- `test_chain_executes_rules_in_order` verifies rule ordering; `test_chain_passes_when_all_rules_pass` checks acceptance.
- The rule/adapter tests cover blocking, amount and daily boundaries, Cairo day boundaries, eligible states, velocity windows and expiration of temporary blocks.
- The three payment-history adapter tests cover amount, count and the injected port.
- Commit `244e275` added the chain and tests together; this is not represented as a separate Red–Green–Refactor TDD sequence. The independently verified three-commit TDD example is documented in `strategy.md`.
- Final local Fraud module statement coverage on 2026-12-16: **100% (76/76)**. The 586-test regression suite passed. This percentage is for `app/modules/fraud`, not the entire payment adapter package.
