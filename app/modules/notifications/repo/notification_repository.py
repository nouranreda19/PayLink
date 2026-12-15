
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.notifications.domain.enums import NotificationStatus
from app.modules.notifications.models import Notification


class NotificationRepository:
    """Handles database persistence for notifications."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def add(self, notification: Notification) -> Notification:
        """Add a notification and flush it to the database."""
        self.db.add(notification)
        self.db.flush()
        return notification

    def get_by_id(self, notification_id: str) -> Notification | None:
        """Retrieve a notification by its ID."""
        return self.db.get(Notification, notification_id)

    def get_by_event_and_channel(
        self,
        event_id: str,
        channel: str,
    ) -> Notification | None:
        """Retrieve an existing notification for an event and channel."""
        statement = select(Notification).where(
            Notification.event_id == event_id,
            Notification.channel == channel,
        )

        return self.db.scalar(statement)

    def list_by_payment(self, payment_id: str) -> list[Notification]:
        """Retrieve all notifications associated with a payment."""
        statement = (
            select(Notification)
            .where(Notification.payment_id == payment_id)
            .order_by(Notification.created_at)
        )

        return list(self.db.scalars(statement).all())

    def list_retryable(
        self,
        retry_before: datetime,
        limit: int = 100,
    ) -> list[Notification]:
        """Retrieve failed notifications that are due for another attempt."""
        statement = (
            select(Notification)
            .where(
                Notification.status == NotificationStatus.FAILED.value,
                Notification.retry_count <= Notification.MAX_RETRIES,
                Notification.last_attempt_at.is_not(None),
                Notification.last_attempt_at <= retry_before,
            )
            .order_by(Notification.last_attempt_at)
            .limit(limit)
        )

        return list(self.db.scalars(statement).all())
