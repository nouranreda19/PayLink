
import logging
from datetime import timedelta

from sqlalchemy.orm import Session

from app.modules.accounts_wallet.models import User
from app.modules.notifications.domain.enums import (
    NotificationChannel,
    NotificationStatus,
)
from app.modules.notifications.domain.events import PaymentEvent
from app.modules.notifications.models import Notification
from app.modules.notifications.repo.notification_repository import (
    NotificationRepository,
)
from app.modules.notifications.service.provider import NotificationProvider
from app.modules.notifications.service.templates import (
    build_notification_message,
)
from app.shared.clock import Clock

logger = logging.getLogger(__name__)


class NotificationService:
    """Coordinates notification creation, delivery, and retries."""

    def __init__(
        self,
        db: Session,
        clock: Clock,
        sms_provider: NotificationProvider,
        push_provider: NotificationProvider,
        email_provider: NotificationProvider,
        retry_interval: timedelta = timedelta(minutes=1),
    ) -> None:
        if retry_interval.total_seconds() <= 0:
            raise ValueError("Retry interval must be positive.")

        self.db = db
        self.clock = clock
        self.repository = NotificationRepository(db)
        self.providers = {
            NotificationChannel.SMS.value: sms_provider,
            NotificationChannel.PUSH.value: push_provider,
            NotificationChannel.EMAIL.value: email_provider,
        }
        self.retry_interval = retry_interval

    def _resolve_recipient(
        self,
        notification: Notification,
    ) -> str:
        """Resolve the destination for a notification channel."""

        user = self.db.get(User, notification.user_id)

        if user is None:
            raise ValueError(
                f"User '{notification.user_id}' was not found."
            )

        if notification.channel == NotificationChannel.SMS.value:
            return user.phone_number

        if notification.channel == NotificationChannel.PUSH.value:
            # The current mock uses the user ID as its recipient.
            # A real push provider will need a registered device token.
            return user.id

        if notification.channel == NotificationChannel.EMAIL.value:
            return user.email

        raise ValueError(
            f"Unsupported notification channel: {notification.channel}"
        )

    def _send_attempt(
        self,
        notification: Notification,
    ) -> None:
        """Attempt delivery and persist the resulting status."""

        success = False

        try:
            recipient = self._resolve_recipient(notification)
            provider = self.providers[notification.channel]

            success = provider.send(
                recipient=recipient,
                message=notification.message_body,
            )

        except Exception:
            logger.exception(
                "Notification delivery failed: %s",
                notification.id,
            )

        notification.last_attempt_at = self.clock.now()
        notification.record_attempt(success=success)

        try:
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise


    def handle_event(
        self,
        event: PaymentEvent,
    ) -> list[Notification]:
        """Create and deliver notifications without duplicating an event."""

        message = build_notification_message(event)
        notifications = []

        for channel in (
            NotificationChannel.SMS,
            NotificationChannel.PUSH,
            NotificationChannel.EMAIL,
        ):
            existing = self.repository.get_by_event_and_channel(
                event_id=event.event_id,
                channel=channel.value,
            )

            if existing is not None:
                notifications.append(existing)
                continue

            notification = Notification(
                event_id=event.event_id,
                user_id=event.user_id,
                payment_id=event.payment_id,
                channel=channel.value,
                message_body=message,
                status=NotificationStatus.PENDING.value,
                retry_count=0,
                created_at=self.clock.now(),
            )

            self.repository.add(notification)
            self._send_attempt(notification)
            notifications.append(notification)

        return notifications


    def retry_due_notifications(self) -> int:
        """Retry failed notifications whose retry interval has elapsed."""

        now = self.clock.now()
        retry_before = now - self.retry_interval

        notifications = self.repository.list_retryable(
            retry_before=retry_before,
        )

        for notification in notifications:
            self._send_attempt(notification)

        return len(notifications)
