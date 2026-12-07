import pytest

from app.modules.payments.state_machine import (
    InvalidStateTransitionError,
    PaymentLifecycle,
    PaymentStatus,
)
from app.shared.clock import FakeClock


# 1. ALL 9 ALLOWED TRANSITIONS (Section 2.5)
def test_allowed_transitions():
    clock = FakeClock()

    # Path A: Initiated -> FundsHeld -> SentToBiller -> Completed
    p1 = PaymentLifecycle(payment_ref="PAY-1", clock=clock)
    assert p1.status == PaymentStatus.INITIATED

    p1.hold_funds(reason="Funds reserved")
    assert p1.status == PaymentStatus.FUNDS_HELD

    p1.send_to_biller(reason="Dispatched to ElectroCo")
    assert p1.status == PaymentStatus.SENT_TO_BILLER

    p1.confirm(reason="Biller confirmed")
    assert p1.status == PaymentStatus.COMPLETED

    # Path B: Initiated -> Rejected
    p2 = PaymentLifecycle(payment_ref="PAY-2", clock=clock)
    p2.reject(reason="Daily limit exceeded")
    assert p2.status == PaymentStatus.REJECTED

    # Path C: SentToBiller -> Failed -> Refunded
    p3 = PaymentLifecycle(payment_ref="PAY-3", clock=clock)
    p3.hold_funds(reason="Held")
    p3.send_to_biller(reason="Sent")
    p3.refuse(reason="AquaCo rejected")
    assert p3.status == PaymentStatus.FAILED

    p3.release_hold(reason="Hold released to wallet")
    assert p3.status == PaymentStatus.REFUNDED

    # Path D: SentToBiller -> Unknown -> Completed
    p4 = PaymentLifecycle(payment_ref="PAY-4", clock=clock)
    p4.hold_funds(reason="Held")
    p4.send_to_biller(reason="Sent")
    p4.timeout(reason="10s timeout exceeded")
    assert p4.status == PaymentStatus.UNKNOWN

    p4.confirm(reason="Confirmed on retry")
    assert p4.status == PaymentStatus.COMPLETED

    # Path E: SentToBiller -> Unknown -> Failed -> Refunded
    p5 = PaymentLifecycle(payment_ref="PAY-5", clock=clock)
    p5.hold_funds(reason="Held")
    p5.send_to_biller(reason="Sent")
    p5.timeout(reason="No callback in 300s")
    assert p5.status == PaymentStatus.UNKNOWN

    p5.refuse(reason="Not found in settlement file")
    assert p5.status == PaymentStatus.FAILED

    p5.release_hold(reason="Hold released")
    assert p5.status == PaymentStatus.REFUNDED


# 2. FORBIDDEN TRANSITIONS (Must raise error and keep state unchanged)
def test_forbidden_direct_jump_initiated_to_completed():
    p = PaymentLifecycle(payment_ref="PAY-ERR-1", clock=FakeClock())
    with pytest.raises(InvalidStateTransitionError):
        p.confirm(reason="Illegal skip")
    assert p.status == PaymentStatus.INITIATED


def test_critical_rule_unknown_never_refunded_automatically():
    p = PaymentLifecycle(payment_ref="PAY-ERR-2", clock=FakeClock())
    p.hold_funds("Held")
    p.send_to_biller("Sent")
    p.timeout("Timeout")
    assert p.status == PaymentStatus.UNKNOWN

    # Attempting to release/refund directly from Unknown MUST fail
    with pytest.raises(InvalidStateTransitionError):
        p.release_hold(reason="Attempted auto-refund on Unknown")
    assert p.status == PaymentStatus.UNKNOWN


@pytest.mark.parametrize("final_path", ["COMPLETED", "REJECTED", "REFUNDED"])
def test_final_states_cannot_transition(final_path: str):
    p = PaymentLifecycle(payment_ref="PAY-FINAL", clock=FakeClock())
    if final_path == "REJECTED":
        p.reject("Fraud fail")
    elif final_path == "COMPLETED":
        p.hold_funds("Held")
        p.send_to_biller("Sent")
        p.confirm("OK")
    elif final_path == "REFUNDED":
        p.hold_funds("Held")
        p.send_to_biller("Sent")
        p.refuse("Fail")
        p.release_hold("Released")

    expected = p.status
    for action in [
        lambda: p.hold_funds("x"),
        lambda: p.reject("x"),
        lambda: p.send_to_biller("x"),
        lambda: p.confirm("x"),
        lambda: p.refuse("x"),
        lambda: p.timeout("x"),
        lambda: p.release_hold("x"),
    ]:
        with pytest.raises(InvalidStateTransitionError):
            action()
        assert p.status == expected


# 3. STATE HISTORY RECORDING
def test_state_history_records_every_transition():
    clock = FakeClock()
    p = PaymentLifecycle(payment_ref="PAY-HIST", clock=clock)
    p.hold_funds("Funds held")
    clock.advance(seconds=2)
    p.send_to_biller("Sent to ElectroCo")
    clock.advance(seconds=1)
    p.confirm("Paid")

    assert len(p.history) == 3
    assert p.history[0].from_state == PaymentStatus.INITIATED
    assert p.history[0].to_state == PaymentStatus.FUNDS_HELD
    assert p.history[0].reason == "Funds held"

    assert p.history[2].from_state == PaymentStatus.SENT_TO_BILLER
    assert p.history[2].to_state == PaymentStatus.COMPLETED
    assert p.history[2].timestamp == clock.now()
def test_rehydrate_from_persisted_status():
    clock = FakeClock()
    p = PaymentLifecycle(
        payment_ref="PAY-DB-1",
        clock=clock,
        initial_status=PaymentStatus.UNKNOWN,
    )
    assert p.status == PaymentStatus.UNKNOWN
    assert p.history == []

    p.confirm(reason="Confirmed on retry")
    assert p.status == PaymentStatus.COMPLETED
    assert len(p.history) == 1
    assert p.history[0].from_state == PaymentStatus.UNKNOWN
