
import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.modules.notifications.domain.enums import (
    NotificationChannel,
    NotificationStatus,
)
from app.shared.database import Base


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint(
            "event_id",
            "channel",
            name="uq_notifications_event_channel",
        ),
    )

    MAX_RETRIES = 3  # 1 initial attempt + 3 retries = 4 total attempts

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )

    event_id: Mapped[str] = mapped_column(
        String(36),
        nullable=False,
    )

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )

    payment_id: Mapped[str] = mapped_column(
        ForeignKey("payments.id"),
        nullable=False,
        index=True,
    )

    channel: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
    )

    message_body: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        default=NotificationStatus.PENDING.value,
        nullable=False,
    )

    retry_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )

    last_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    def record_attempt(self, success: bool) -> None:
        """Record a delivery result and update notification status."""

        if self.status in (
            NotificationStatus.DELIVERED.value,
            NotificationStatus.UNDELIVERED.value,
        ):
            return

        if success:
            self.status = NotificationStatus.DELIVERED.value
            return

        if self.retry_count < self.MAX_RETRIES:
            self.retry_count += 1
            self.status = NotificationStatus.FAILED.value
        else:
            self.status = NotificationStatus.UNDELIVERED.value
