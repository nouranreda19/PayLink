from app.modules.notifications.domain.events import (
    PaymentCompleted,
    PaymentFailed,
    PaymentRejected,
)
from app.modules.notifications.service.in_process_event_publisher import (
    InProcessPaymentEventPublisher,
)
from app.modules.notifications.service.notification_observer import (
    NotificationObserver,
)


class FakeNotificationService:
    def __init__(self):
        self.received_events = []

    def handle_event(self, event):
        self.received_events.append(event)


def test_publisher_notifies_subscribed_observer():
    publisher = InProcessPaymentEventPublisher()
    notification_service = FakeNotificationService()
    observer = NotificationObserver(notification_service)

    publisher.subscribe(observer.handle)

    event = PaymentCompleted(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
    )

    publisher.publish(event)

    assert notification_service.received_events == [event]


def test_publisher_notifies_multiple_observers():
    publisher = InProcessPaymentEventPublisher()

    first_events = []
    second_events = []

    publisher.subscribe(first_events.append)
    publisher.subscribe(second_events.append)

    event = PaymentFailed(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
        reason="Biller refused payment",
        funds_returned=True,
    )

    publisher.publish(event)

    assert first_events == [event]
    assert second_events == [event]


def test_publisher_does_not_register_same_handler_twice():
    publisher = InProcessPaymentEventPublisher()
    received_events = []

    publisher.subscribe(received_events.append)
    publisher.subscribe(received_events.append)

    event = PaymentCompleted(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
    )

    publisher.publish(event)

    assert received_events == [event]


def test_handler_failure_does_not_stop_other_observers():
    publisher = InProcessPaymentEventPublisher()
    received_events = []

    def failing_handler(event):
        raise RuntimeError("Notification provider failed")

    publisher.subscribe(failing_handler)
    publisher.subscribe(received_events.append)

    event = PaymentRejected(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
        reason="Fraud check failed",
    )

    publisher.publish(event)

    assert received_events == [event]


def test_publisher_does_nothing_without_subscribers():
    publisher = InProcessPaymentEventPublisher()

    event = PaymentCompleted(
        payment_id="payment-1",
        user_id="user-1",
        payment_reference="PAY-123",
    )

    publisher.publish(event)
