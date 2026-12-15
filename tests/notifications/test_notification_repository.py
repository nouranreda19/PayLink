
from datetime import UTC, datetime, timedelta
import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

import app.modules.accounts_wallet.models  # noqa: F401
import app.modules.biller_catalog.models  # noqa: F401
import app.modules.payments.models  # noqa: F401
from app.modules.notifications.domain.enums import NotificationStatus
from app.modules.notifications.models import Notification
from app.modules.notifications.repo.notification_repository import (
    NotificationRepository,
)
from app.shared.database import Base


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)

    session_factory = sessionmaker(bind=engine)
    session = session_factory()

    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def create_notification(
    *,
    event_id=None,
    payment_id="payment-1",
    channel="SMS",
    status=NotificationStatus.PENDING.value,
    retry_count=0,
    last_attempt_at=None,
    created_at=None,
):
    return Notification(
        event_id=event_id or str(uuid.uuid4()),
        user_id="user-1",
        payment_id=payment_id,
        channel=channel,
        message_body="Your payment was completed.",
        status=status,
        retry_count=retry_count,
        last_attempt_at=last_attempt_at,
        created_at=created_at or datetime.now(UTC),
    )


def test_add_and_get_notification(db_session):
    repository = NotificationRepository(db_session)

    notification = create_notification()

    saved = repository.add(notification)

    assert saved.id is not None
    assert saved.event_id == notification.event_id

    retrieved = repository.get_by_id(saved.id)

    assert retrieved is not None
    assert retrieved.payment_id == "payment-1"
    assert retrieved.message_body == "Your payment was completed."


def test_get_by_id_returns_none_for_missing_notification(db_session):
    repository = NotificationRepository(db_session)

    result = repository.get_by_id("missing-id")

    assert result is None


def test_list_by_payment_returns_only_matching_notifications(db_session):
    repository = NotificationRepository(db_session)

    first = create_notification(
        payment_id="payment-1",
        created_at=datetime(2026, 12, 13, 10, 0, tzinfo=UTC),
    )
    second = create_notification(
        payment_id="payment-1",
        created_at=datetime(2026, 12, 13, 11, 0, tzinfo=UTC),
    )
    other = create_notification(payment_id="payment-2")

    repository.add(first)
    repository.add(second)
    repository.add(other)

    results = repository.list_by_payment("payment-1")

    assert len(results) == 2
    assert [item.id for item in results] == [first.id, second.id]


def test_list_retryable_returns_only_due_failed_notifications(db_session):
    repository = NotificationRepository(db_session)

    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)

    first_retry = create_notification(
        status=NotificationStatus.FAILED.value,
        retry_count=1,
        last_attempt_at=now - timedelta(minutes=3),
    )

    second_retry = create_notification(
        status=NotificationStatus.FAILED.value,
        retry_count=2,
        last_attempt_at=now - timedelta(minutes=2),
    )

    final_retry = create_notification(
        status=NotificationStatus.FAILED.value,
        retry_count=3,
        last_attempt_at=now - timedelta(minutes=2),
    )

    undelivered = create_notification(
        status=NotificationStatus.UNDELIVERED.value,
        retry_count=3,
        last_attempt_at=now - timedelta(minutes=2),
    )

    delivered = create_notification(
        status=NotificationStatus.DELIVERED.value,
        retry_count=1,
        last_attempt_at=now - timedelta(minutes=2),
    )

    not_due = create_notification(
        status=NotificationStatus.FAILED.value,
        retry_count=1,
        last_attempt_at=now + timedelta(minutes=2),
    )

    missing_attempt_time = create_notification(
        status=NotificationStatus.FAILED.value,
        retry_count=1,
        last_attempt_at=None,
    )

    for notification in (
        first_retry,
        second_retry,
        final_retry,
        undelivered,
        delivered,
        not_due,
        missing_attempt_time,
    ):
        repository.add(notification)

    results = repository.list_retryable(retry_before=now)

    assert len(results) == 3
    assert [item.id for item in results] == [
        first_retry.id,
        second_retry.id,
        final_retry.id,
    ]


def test_same_event_can_have_sms_and_push_notifications(db_session):
    repository = NotificationRepository(db_session)

    event_id = str(uuid.uuid4())

    sms = create_notification(event_id=event_id, channel="SMS")
    push = create_notification(event_id=event_id, channel="PUSH")

    repository.add(sms)
    repository.add(push)

    results = (
        db_session.query(Notification)
        .filter(Notification.event_id == event_id)
        .all()
    )

    assert len(results) == 2
    assert {item.channel for item in results} == {"SMS", "PUSH"}


def test_duplicate_event_and_channel_is_rejected(db_session):
    repository = NotificationRepository(db_session)

    event_id = str(uuid.uuid4())

    first = create_notification(event_id=event_id, channel="SMS")
    duplicate = create_notification(event_id=event_id, channel="SMS")

    repository.add(first)

    with pytest.raises(IntegrityError):
        repository.add(duplicate)

    db_session.rollback()
