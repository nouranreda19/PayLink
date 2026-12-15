
import pytest

from app.modules.notifications.domain.enums import (
    NotificationChannel,
    NotificationStatus,
)
from app.modules.notifications.models import Notification


@pytest.mark.parametrize(
    "channel",
    [
        NotificationChannel.SMS.value,
        NotificationChannel.PUSH.value,
    ],
)
def test_notification_becomes_undelivered_after_three_failed_attempts(
    channel,
):
    notification = Notification(
        channel=channel,
        status=NotificationStatus.PENDING.value,
        retry_count=0,
    )

     # Initial attempt + 3 retries.
    for attempt in range(1, 5):
        notification.record_attempt(success=False)

        if attempt < 4:
            assert notification.retry_count == attempt
            assert notification.status == NotificationStatus.FAILED.value
        else:
            assert notification.retry_count == 3
            assert notification.status == NotificationStatus.UNDELIVERED.value


def test_successful_retry_stops_further_attempts():
    notification = Notification(
        channel=NotificationChannel.SMS.value,
        status=NotificationStatus.PENDING.value,
        retry_count=0,
    )

    notification.record_attempt(success=False)

    assert notification.status == NotificationStatus.FAILED.value

    notification.record_attempt(success=True)

    assert notification.status == NotificationStatus.DELIVERED.value
    assert notification.retry_count == 1

    # A delivered notification must not change again.
    notification.record_attempt(success=False)

    assert notification.status == NotificationStatus.DELIVERED.value
    assert notification.retry_count == 1


@pytest.mark.parametrize(
    "terminal_status",
    [
        NotificationStatus.DELIVERED.value,
        NotificationStatus.UNDELIVERED.value,
    ],
)
def test_terminal_notification_status_cannot_change(terminal_status):
    notification = Notification(
        channel=NotificationChannel.PUSH.value,
        status=terminal_status,
        retry_count=2,
    )

    notification.record_attempt(success=False)

    assert notification.status == terminal_status
    assert notification.retry_count == 2
