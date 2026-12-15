from typing import Protocol

from app.modules.notifications.domain.events import PaymentEvent


class PaymentEventPublisher(Protocol):
    """Port for publishing payment outcome events."""

    def publish(self, event: PaymentEvent) -> None:
        """Publish a payment outcome event to registered consumers."""
        ...
