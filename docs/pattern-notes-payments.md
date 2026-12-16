# Design Pattern Notes — Payment Processing Module

**Author:** Noorhan (Payment Processing & Product Lead)  
**Module:** `app/modules/payments/`  
**Patterns Covered:** State Pattern (`PaymentLifecycle`) & Command Pattern (`PaymentCommand` hierarchy)

---

## 1. State Pattern (`PaymentLifecycle` & `PaymentState`)

### Problem
A PayLink bill payment moves through eight lifecycle states (`Initiated`, `FundsHeld`, `SentToBiller`, `Completed`, `Failed`, `Unknown`, `Rejected`, `Refunded`). Without explicit state encapsulation, transition rules scatter across `PaymentService`, webhook handlers, retry workers, and reconciliation jobs as nested `if/elif` checks—creating high risk of illegal transitions (such as refunding an `Unknown` payment before biller confirmation, or mutating terminal states like `Completed` and `Refunded`) and missing audit entries in `payment_state_history`.

### Code Before (Procedural Conditional Checks)
```python
# Anti-pattern: scattered status checks in service methods
if payment.state == "Unknown":
    if biller_status == "CONFIRMED":
        payment.state = "Completed"
    elif biller_status == "REFUSED":
        payment.state = "Failed"
        # Easy to forget transitioning Failed -> Refunded or recording history
elif payment.state == "Completed":
    raise ValueError("Invalid transition")
```

### AI Prompt Used
> "Design a strict State Pattern in Python for PayLink's payment lifecycle (`Initiated`, `FundsHeld`, `SentToBiller`, `Completed`, `Failed`, `Unknown`, `Rejected`, `Refunded`). Every illegal transition must raise a domain exception, `Unknown` must never allow direct `release_hold` without first transitioning to `Failed`, and every valid transition must append an immutable `StateTransitionRecord` using an injected `Clock`."

### Summary of AI Response & Critical Evaluation
- **What the AI proposed:** An abstract `PaymentState` base class, concrete state classes for all 8 states, a `PaymentLifecycle` context class, and an in-memory `history` list of `StateTransitionRecord` objects.
- **Critique & Refinements Applied:**
  1. *Initial flaw in AI output:* The AI initially allowed `UnknownState.release_hold()` to jump directly to `RefundedState`, violating PayLink's business rule that a refused `Unknown` payment must first record `Failed` before releasing the wallet hold to `Refunded` (`Unknown -> Failed -> Refunded`).
  2. *Fix applied:* Removed `release_hold()` from `UnknownState` and kept it exclusively on `FailedState`, ensuring every refund audit trail records both the biller refusal (`Failed`) and the wallet hold release (`Refunded`).
  3. *Registry lookup:* Added `STATE_REGISTRY` mapping `PaymentStatus` enum values to concrete `PaymentState` classes so `PaymentLifecycle` can be rehydrated cleanly from persisted database rows.

### Final Implementation (`app/modules/payments/state_machine.py`)
```python
class PaymentState(ABC):
    status: PaymentStatus

    def _reject_transition(self, action: str) -> None:
        raise InvalidStateTransitionError(
            f"Cannot perform '{action}' while payment is in state '{self.status.value}'"
        )

    def hold_funds(self, ctx: "PaymentLifecycle", reason: str) -> None:
        self._reject_transition("hold_funds")

    def reject(self, ctx: "PaymentLifecycle", reason: str) -> None:
        self._reject_transition("reject")

    def send_to_biller(self, ctx: "PaymentLifecycle", reason: str) -> None:
        self._reject_transition("send_to_biller")

    def confirm(self, ctx: "PaymentLifecycle", reason: str) -> None:
        self._reject_transition("confirm")

    def refuse(self, ctx: "PaymentLifecycle", reason: str) -> None:
        self._reject_transition("refuse")

    def timeout(self, ctx: "PaymentLifecycle", reason: str) -> None:
        self._reject_transition("timeout")

    def release_hold(self, ctx: "PaymentLifecycle", reason: str) -> None:
        self._reject_transition("release_hold")


class UnknownState(PaymentState):
    status = PaymentStatus.UNKNOWN

    def confirm(self, ctx: "PaymentLifecycle", reason: str) -> None:
        ctx._transition_to(CompletedState(), reason)

    def refuse(self, ctx: "PaymentLifecycle", reason: str) -> None:
        ctx._transition_to(FailedState(), reason)


class FailedState(PaymentState):
    status = PaymentStatus.FAILED

    def release_hold(self, ctx: "PaymentLifecycle", reason: str) -> None:
        ctx._transition_to(RefundedState(), reason)
```

---

## 2. Command Pattern (`PaymentCommand` & `PaymentCommandInvoker`)

### Problem
Asynchronous payment resolution involves three distinct background and webhook triggers:
1. Expiring `SentToBiller` payments when an async biller (e.g., TopUpNet) misses its callback deadline (`US-14` / Hard Case 2).
2. Re-querying `Unknown` payments at 1-minute, 5-minute, and 15-minute intervals (`US-12`, `US-13`).
3. Logging and applying incoming asynchronous biller webhooks, including duplicate and conflicting callbacks (`US-30` / Hard Case 6).

Embedding all scheduling, deduplication, and execution logic inside `PaymentService` would bloat the service and make background job execution hard to test deterministically.

### Code Before (Monolithic Service Methods)
```python
# Anti-pattern: scheduler directly mutating models and mixing polling/webhook logic
def process_background_jobs(db, clock):
    for p in db.query(Payment).filter(Payment.state.in_(["SentToBiller", "Unknown"])):
        # Inline deadline math, inline HTTP calls, inline callback logging
        ...
```

### AI Prompt Used
> "Refactor PayLink's asynchronous payment resolution tasks (callback deadline expiry, 1m/5m/15m status retries for `Unknown` payments, and idempotent biller webhook callback handling) using the Command Pattern in `app/modules/payments/commands.py`, coordinated by a `PaymentCommandInvoker` using our injected `Clock`."

### Summary of AI Response & Critical Evaluation
- **What the AI proposed:** A `PaymentCommand` abstract base class with `execute()`, three concrete commands (`RetryUnknownPaymentCommand`, `HandleBillerCallbackCommand`, `ExpireCallbackDeadlineCommand`), and `PaymentCommandInvoker.run_due_tasks()`.
- **Critique & Refinements Applied:**
  1. *Initial flaw in AI output:* The AI skipped saving `BillerCallback` rows when a payment was already in a terminal state (`Completed`, `Failed`, `Refunded`), which would violate `US-30` (Hard Case 6), requiring duplicate and conflicting callbacks to be persisted and flagged (`is_duplicate=True`, `is_conflicting=True`) for support auditability.
  2. *Fix applied:* Updated `HandleBillerCallbackCommand.execute()` to always persist the `BillerCallback` audit record with `is_duplicate` and `is_conflicting` flags before returning early on terminal states.
  3. *Timezone normalization:* Added explicit `tzinfo` alignment in `ExpireCallbackDeadlineCommand` and `PaymentCommandInvoker` so SQLite (naive datetimes in tests) and SQL Server (`DATETIMEOFFSET` in production) behave identically.

### Final Implementation (`app/modules/payments/commands.py`)
```python
class PaymentCommand(ABC):
    """Command interface for asynchronous payment resolution actions."""

    @abstractmethod
    def execute(self) -> None:
        ...


class PaymentCommandInvoker:
    """Executes due retry and deadline-expiry commands across pending payments."""

    RETRY_OFFSETS_MINUTES = (1, 5, 15)

    def __init__(self, service: PaymentService) -> None:
        self.service = service

    def run_due_tasks(self) -> int:
        now = self.service.clock.now()
        executed = 0
        pending = (
            self.service.db.query(Payment)
            .filter(
                Payment.state.in_(
                    [PaymentStatus.SENT_TO_BILLER.value, PaymentStatus.UNKNOWN.value]
                )
            )
            .all()
        )
        for payment in pending:
            if payment.state == PaymentStatus.SENT_TO_BILLER.value:
                created = payment.created_at
                if created.tzinfo is None:
                    created = created.replace(tzinfo=now.tzinfo)
                if now >= created + self.service.get_callback_timeout():
                    ExpireCallbackDeadlineCommand(self.service, payment.reference).execute()
                    executed += 1
                continue

            if (
                payment.state == PaymentStatus.UNKNOWN.value
                and payment.unknown_since is not None
                and payment.retry_count < len(self.RETRY_OFFSETS_MINUTES)
            ):
                unknown_since = payment.unknown_since
                if unknown_since.tzinfo is None:
                    unknown_since = unknown_since.replace(tzinfo=now.tzinfo)
                due_at = unknown_since + timedelta(
                    minutes=self.RETRY_OFFSETS_MINUTES[payment.retry_count]
                )
                if now >= due_at:
                    RetryUnknownPaymentCommand(self.service, payment.reference).execute()
                    executed += 1
        return executed
