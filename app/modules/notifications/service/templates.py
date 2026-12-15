
from app.modules.notifications.domain.events import (
    PaymentCompleted,
    PaymentEvent,
    PaymentFailed,
    PaymentRejected,
)


def build_notification_message(event: PaymentEvent) -> str:
    """Build the customer-facing message for a payment outcome."""

    if isinstance(event, PaymentCompleted):
        return (
            f"PayLink: Your payment {event.payment_reference} "
            "was completed successfully."
        )

    if isinstance(event, PaymentFailed):
        message = (
            f"PayLink: Your payment {event.payment_reference} "
            f"failed. Reason: {event.reason}."
        )

        if event.funds_returned:
            message += " The held funds have been returned."
        else:
            message += " Please contact support regarding your funds."

        return message

    if isinstance(event, PaymentRejected):
        return (
            f"PayLink: Your payment {event.payment_reference} "
            f"was rejected. Reason: {event.reason}. "
            "No funds were held."
        )

    raise TypeError(f"Unsupported payment event: {type(event).__name__}")
