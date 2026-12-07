from abc import ABC
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from app.shared.clock import Clock


class PaymentStatus(str, Enum):
    INITIATED = "Initiated"
    FUNDS_HELD = "FundsHeld"
    SENT_TO_BILLER = "SentToBiller"
    COMPLETED = "Completed"
    FAILED = "Failed"
    UNKNOWN = "Unknown"
    REFUNDED = "Refunded"
    REJECTED = "Rejected"


class InvalidStateTransitionError(Exception):
    """Raised when an action is not allowed in the current payment state."""


@dataclass(frozen=True, slots=True)
class StateTransitionRecord:
    payment_ref: str
    from_state: PaymentStatus
    to_state: PaymentStatus
    timestamp: datetime
    reason: str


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


class InitiatedState(PaymentState):
    status = PaymentStatus.INITIATED

    def hold_funds(self, ctx: "PaymentLifecycle", reason: str) -> None:
        ctx._transition_to(FundsHeldState(), reason)

    def reject(self, ctx: "PaymentLifecycle", reason: str) -> None:
        ctx._transition_to(RejectedState(), reason)


class FundsHeldState(PaymentState):
    status = PaymentStatus.FUNDS_HELD

    def send_to_biller(self, ctx: "PaymentLifecycle", reason: str) -> None:
        ctx._transition_to(SentToBillerState(), reason)


class SentToBillerState(PaymentState):
    status = PaymentStatus.SENT_TO_BILLER

    def confirm(self, ctx: "PaymentLifecycle", reason: str) -> None:
        ctx._transition_to(CompletedState(), reason)

    def refuse(self, ctx: "PaymentLifecycle", reason: str) -> None:
        ctx._transition_to(FailedState(), reason)

    def timeout(self, ctx: "PaymentLifecycle", reason: str) -> None:
        ctx._transition_to(UnknownState(), reason)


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


class CompletedState(PaymentState):
    status = PaymentStatus.COMPLETED


class RejectedState(PaymentState):
    status = PaymentStatus.REJECTED


class RefundedState(PaymentState):
    status = PaymentStatus.REFUNDED


STATE_REGISTRY: dict[PaymentStatus, type[PaymentState]] = {
    PaymentStatus.INITIATED: InitiatedState,
    PaymentStatus.FUNDS_HELD: FundsHeldState,
    PaymentStatus.SENT_TO_BILLER: SentToBillerState,
    PaymentStatus.COMPLETED: CompletedState,
    PaymentStatus.FAILED: FailedState,
    PaymentStatus.UNKNOWN: UnknownState,
    PaymentStatus.REFUNDED: RefundedState,
    PaymentStatus.REJECTED: RejectedState,
}


class PaymentLifecycle:
    def __init__(
        self,
        payment_ref: str,
        clock: Clock,
        initial_status: PaymentStatus = PaymentStatus.INITIATED,
    ) -> None:
        self.payment_ref = payment_ref
        self._clock = clock
        self._state: PaymentState = STATE_REGISTRY[initial_status]()
        self.history: list[StateTransitionRecord] = []

    @property
    def status(self) -> PaymentStatus:
        return self._state.status

    def _transition_to(self, new_state: PaymentState, reason: str) -> None:
        record = StateTransitionRecord(
            payment_ref=self.payment_ref,
            from_state=self._state.status,
            to_state=new_state.status,
            timestamp=self._clock.now(),
            reason=reason,
        )
        self._state = new_state
        self.history.append(record)

    def hold_funds(self, reason: str) -> None:
        self._state.hold_funds(self, reason)

    def reject(self, reason: str) -> None:
        self._state.reject(self, reason)

    def send_to_biller(self, reason: str) -> None:
        self._state.send_to_biller(self, reason)

    def confirm(self, reason: str) -> None:
        self._state.confirm(self, reason)

    def refuse(self, reason: str) -> None:
        self._state.refuse(self, reason)

    def timeout(self, reason: str) -> None:
        self._state.timeout(self, reason)

    def release_hold(self, reason: str) -> None:
        self._state.release_hold(self, reason)