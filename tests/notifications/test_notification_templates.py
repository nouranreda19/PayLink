from app.modules.notifications.domain.events import (
    PaymentCompleted,
    PaymentFailed,
    PaymentRejected,
)
from app.modules.notifications.service.templates import (
    build_notification_message,
)


def test_completed_message_contains_payment_reference():
    event = PaymentCompleted(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
    )

    message = build_notification_message(event)

    assert "PAY-123" in message
    assert "completed successfully" in message


def test_failed_message_includes_reason_and_refund():
    event = PaymentFailed(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
        reason="Biller refused payment",
        funds_returned=True,
    )

    message = build_notification_message(event)

    assert "PAY-123" in message
    assert "Biller refused payment" in message
    assert "funds have been returned" in message


def test_failed_message_does_not_claim_refund_when_not_returned():
    event = PaymentFailed(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
        reason="Payment failure",
        funds_returned=False,
    )

    message = build_notification_message(event)

    assert "Please contact support" in message
    assert "funds have been returned" not in message


def test_rejected_message_explains_no_funds_were_held():
    event = PaymentRejected(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
        reason="Fraud check failed",
    )

    message = build_notification_message(event)

    assert "PAY-123" in message
    assert "Fraud check failed" in message
    assert "No funds were held" in message
