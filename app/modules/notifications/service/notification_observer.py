
from app.modules.notifications.domain.events import PaymentEvent
from app.modules.notifications.service.notification_service import (
    NotificationService,
)


class NotificationObserver:
    """Observes payment outcome events and handles notifications."""

    def __init__(self, notification_service: NotificationService) -> None:
        self.notification_service = notification_service

    def handle(self, event: PaymentEvent) -> None:
        """Receive a payment event and process its notifications."""
        self.notification_service.handle_event(event)
