import logging
from collections.abc import Callable

from app.modules.notifications.domain.events import PaymentEvent
from app.shared.ports.payment_event_publisher import PaymentEventPublisher

logger = logging.getLogger(__name__)

PaymentEventHandler = Callable[[PaymentEvent], None]


class InProcessPaymentEventPublisher(PaymentEventPublisher):
    """Publishes payment events to registered in-process observers."""

    def __init__(self) -> None:
        self._handlers: list[PaymentEventHandler] = []

    def subscribe(self, handler: PaymentEventHandler) -> None:
        """Register an event handler."""
        if handler not in self._handlers:
            self._handlers.append(handler)

    def publish(self, event: PaymentEvent) -> None:
        """Notify all registered observers without propagating their failures."""
        for handler in tuple(self._handlers):
            try:
                handler(event)
            except Exception:
                logger.exception(
                    "Payment event handler failed for %s",
                    type(event).__name__,
                )
