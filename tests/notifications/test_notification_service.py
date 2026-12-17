from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.modules.accounts_wallet.models
import app.modules.biller_catalog.models
import app.modules.payments.models  # noqa: F401
from app.modules.accounts_wallet.models import User
from app.modules.notifications.domain.enums import (
    NotificationChannel,
    NotificationStatus,
)
from app.modules.notifications.domain.events import (
    PaymentCompleted,
    PaymentFailed,
)
from app.modules.notifications.models import Notification
from app.modules.notifications.service.mock_providers import (
    MockEmailProvider,
    MockPushProvider,
    MockSmsProvider,
)
from app.modules.notifications.service.notification_service import (
    NotificationService,
)
from app.modules.notifications.service.provider_config import (
    NotificationProviderConfig,
)
from app.modules.payments.models import Payment
from app.shared.clock import FakeClock
from app.shared.database import Base


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)

    session_factory = sessionmaker(bind=engine)
    session = session_factory()

    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)

    user = User(
        id="user-1",
        full_name="Test Customer",
        phone_number="+201000000000",
        email="customer@test.com",
        password_hash="test-hash",
        role="CUSTOMER",
        status="ACTIVE",
        created_at=now,
    )

    payment = Payment(
        id="payment-1",
        reference="PAY-123",
        idempotency_key="idem-123",
        request_hash="test-hash",
        customer_id="user-1",
        agent_id=None,
        biller_id="biller-1",
        service_id="service-1",
        customer_inputs={},
        bill_amount=Decimal("100.00"),
        service_fee=Decimal("2.50"),
        total_amount=Decimal("102.50"),
        agent_commission=Decimal("0.00"),
        state="Completed",
        created_at=now,
        updated_at=now,
    )

    session.add_all([user, payment])
    session.commit()

    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def notification_setup(db_session):
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    clock = FakeClock(now)
    config = NotificationProviderConfig()

    sms_provider = MockSmsProvider(config)
    push_provider = MockPushProvider(config)
    email_provider = MockEmailProvider(config)

    # Spy on Email sends without requiring MockEmailProvider to expose attempts.
    email_provider.send = Mock(wraps=email_provider.send)

    service = NotificationService(
        db=db_session,
        clock=clock,
        sms_provider=sms_provider,
        push_provider=push_provider,
        email_provider=email_provider,
    )

    return (
        service,
        clock,
        config,
        sms_provider,
        push_provider,
        email_provider,
    )


def test_handle_completed_event_creates_sms_push_email(
    db_session,
    notification_setup,
):
    service, clock, _, sms_provider, push_provider, email_provider = (
        notification_setup
    )

    event = PaymentCompleted(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
    )

    notifications = service.handle_event(event)

    assert len(notifications) == 3
    assert [item.channel for item in notifications] == [
        NotificationChannel.SMS.value,
        NotificationChannel.PUSH.value,
        NotificationChannel.EMAIL.value,
    ]
    assert all(
        item.status == NotificationStatus.DELIVERED.value
        for item in notifications
    )

    assert len(sms_provider.attempts) == 1
    assert sms_provider.attempts[0][0] == "+201000000000"

    assert len(push_provider.attempts) == 1
    assert push_provider.attempts[0][0] == "user-1"

    assert email_provider.send.call_count == 1

    assert all(
        item.last_attempt_at is not None
        and item.last_attempt_at.replace(tzinfo=UTC) == clock.now()
        for item in notifications
    )

    saved_notifications = db_session.query(Notification).all()
    assert len(saved_notifications) == 3


def test_sms_provider_outage_does_not_change_payment_status(
    db_session,
    notification_setup,
):
    service, clock, config, sms_provider, _, _ = notification_setup

    config.sms_should_fail = True

    event = PaymentCompleted(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
    )

    service.handle_event(event)

    sms_notification = (
        db_session.query(Notification)
        .filter(Notification.channel == NotificationChannel.SMS.value)
        .one()
    )

    assert sms_notification.status == NotificationStatus.FAILED.value
    assert sms_notification.retry_count == 1

    # Three retries after the initial attempt.
    for retry_number in range(1, 4):
        clock.advance(minutes=1)
        assert service.retry_due_notifications() == 1

        if retry_number < 3:
            assert sms_notification.status == NotificationStatus.FAILED.value
            assert sms_notification.retry_count == retry_number + 1
        else:
            assert sms_notification.status == NotificationStatus.UNDELIVERED.value
            assert sms_notification.retry_count == 3

    assert len(sms_provider.attempts) == 4

    payment = db_session.get(Payment, "payment-1")
    assert payment is not None
    assert payment.state == "Completed"


def test_successful_retry_stops_further_delivery_attempts(
    notification_setup,
):
    service, clock, config, sms_provider, _, _ = notification_setup

    config.sms_should_fail = True

    event = PaymentCompleted(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
    )

    notifications = service.handle_event(event)
    sms_notification = notifications[0]

    assert sms_notification.status == NotificationStatus.FAILED.value

    # The provider recovers before the retry.
    config.sms_should_fail = False
    clock.advance(minutes=1)

    assert service.retry_due_notifications() == 1
    assert sms_notification.status == NotificationStatus.DELIVERED.value
    assert sms_notification.retry_count == 1
    assert len(sms_provider.attempts) == 2

    # No more retries after successful delivery.
    clock.advance(minutes=5)
    assert service.retry_due_notifications() == 0
    assert len(sms_provider.attempts) == 2


def test_push_provider_also_uses_retry_policy(
    notification_setup,
):
    service, clock, config, _, push_provider, _ = notification_setup

    config.push_should_fail = True

    event = PaymentCompleted(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
    )

    notifications = service.handle_event(event)
    push_notification = notifications[1]

    assert push_notification.status == NotificationStatus.FAILED.value
    assert push_notification.retry_count == 1

    for retry_number in range(1, 4):
        clock.advance(minutes=1)
        assert service.retry_due_notifications() == 1

        if retry_number < 3:
            assert push_notification.status == NotificationStatus.FAILED.value
            assert push_notification.retry_count == retry_number + 1
        else:
            assert push_notification.status == NotificationStatus.UNDELIVERED.value
            assert push_notification.retry_count == 3

    assert len(push_provider.attempts) == 4


def test_handling_same_event_twice_does_not_send_duplicate_notifications(
    db_session,
    notification_setup,
):
    service, _, _, sms_provider, push_provider, email_provider = (
        notification_setup
    )

    event = PaymentCompleted(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
    )

    first_result = service.handle_event(event)
    second_result = service.handle_event(event)

    # Both calls return the same three notification records.
    assert len(first_result) == 3
    assert len(second_result) == 3
    assert {item.id for item in first_result} == {
        item.id for item in second_result
    }

    # Each provider should receive only one delivery attempt.
    assert len(sms_provider.attempts) == 1
    assert len(push_provider.attempts) == 1
    assert email_provider.send.call_count == 1

    # No duplicate notification records should be created.
    saved_notifications = db_session.query(Notification).all()
    assert len(saved_notifications) == 3
    assert all(
        item.event_id == event.event_id
        for item in saved_notifications
    )

def test_handle_failed_event_creates_sms_push_and_email(
    db_session,
    notification_setup,
):
    service, _, _, sms_provider, push_provider, email_provider = (
        notification_setup
    )

    # A PaymentFailed event represents a failure whose held funds were returned.
    payment = db_session.get(Payment, "payment-1")
    assert payment is not None
    payment.state = "Refunded"
    db_session.commit()

    event = PaymentFailed(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
        reason="Biller declined the payment",
        funds_returned=True,
    )

    notifications = service.handle_event(event)

    assert [item.channel for item in notifications] == [
        NotificationChannel.SMS.value,
        NotificationChannel.PUSH.value,
        NotificationChannel.EMAIL.value,
    ]
    assert all(
        item.status == NotificationStatus.DELIVERED.value
        for item in notifications
    )
    assert all(
        "Biller declined the payment" in item.message_body
        for item in notifications
    )
    assert all(
        "funds have been returned" in item.message_body
        for item in notifications
    )

    assert len(sms_provider.attempts) == 1
    assert sms_provider.attempts[0][0] == "+201000000000"
    assert len(push_provider.attempts) == 1
    assert push_provider.attempts[0][0] == "user-1"
    assert email_provider.send.call_count == 1
    assert email_provider.send.call_args.kwargs["recipient"] == "customer@test.com"

    assert len(db_session.query(Notification).all()) == 3
    assert payment.state == "Refunded"


def test_email_provider_recovers_and_stops_retrying_after_success(
    notification_setup,
):
    service, clock, config, _, _, email_provider = notification_setup
    config.email_should_fail = True

    event = PaymentCompleted(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
    )

    notifications = service.handle_event(event)
    email_notification = next(
        item for item in notifications
        if item.channel == NotificationChannel.EMAIL.value
    )

    assert email_notification.status == NotificationStatus.FAILED.value
    assert email_notification.retry_count == 1
    assert email_provider.send.call_count == 1

    # The Email provider recovers before the first retry.
    config.email_should_fail = False
    clock.advance(minutes=1)

    assert service.retry_due_notifications() == 1
    assert email_notification.status == NotificationStatus.DELIVERED.value
    assert email_notification.retry_count == 1
    assert email_provider.send.call_count == 2

    # A delivered Email must not be retried again.
    clock.advance(minutes=5)
    assert service.retry_due_notifications() == 0
    assert email_provider.send.call_count == 2


def test_email_provider_becomes_undelivered_after_three_retries(
    notification_setup,
):
    service, clock, config, _, _, email_provider = notification_setup
    config.email_should_fail = True

    event = PaymentCompleted(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
    )

    notifications = service.handle_event(event)
    email_notification = next(
        item for item in notifications
        if item.channel == NotificationChannel.EMAIL.value
    )

    assert email_notification.status == NotificationStatus.FAILED.value
    assert email_notification.retry_count == 1

    # The initial attempt is followed by exactly three retries.
    for retry_number in range(1, 4):
        clock.advance(minutes=1)
        assert service.retry_due_notifications() == 1

        if retry_number < 3:
            assert email_notification.status == NotificationStatus.FAILED.value
            assert email_notification.retry_count == retry_number + 1
        else:
            assert email_notification.status == NotificationStatus.UNDELIVERED.value
            assert email_notification.retry_count == 3

    assert email_provider.send.call_count == 4

    clock.advance(minutes=5)
    assert service.retry_due_notifications() == 0
    assert email_provider.send.call_count == 4
