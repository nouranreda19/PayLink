# Observer Pattern – Notifications

## Problem
Payment processing needed to notify customers about completed, failed, and rejected payments without making the payment flow depend on SMS or PUSH delivery. Notification handling therefore needed to react to payment events independently.

## Code Before
Before the Notifications Observer flow was connected, the Payment Service already published payment outcome events, but there was no completed Notifications receiving path to handle them.

```python
self.event_publisher.publish(
    routing_key=routing_key,
    payload=payload,
)
```

## AI Refactoring Prompt and Answer
**Prompt:**

> **PayLink – Notifications Module & Observer Pattern**
>
> Act as a senior Python backend developer reviewing the existing PayLink project.
>
> Inspect the current implementation before suggesting changes. Understand the existing payment flow and propose how the Notifications module should receive and handle payment events using the Observer Pattern.
>
> Design a suitable event-driven communication flow between payment processing and notification delivery. Explain the role of asynchronous messaging and how the Observer Pattern can be used to handle payment events without tightly coupling the two modules.
>
> Ensure that:
> 1. Successful and failed payments trigger the required SMS and PUSH notifications.
> 2. Biller refusal notifications include the failure reason.
> 3. SMS failures are retried up to 3 attempts and marked as undelivered if all attempts fail.
> 4. Notification failures never affect payment completion or change the payment status.
> 5. Payment events remain compatible with other system components.
> 6. Notification delivery remains independent of payment processing.
>
> First explain the existing payment flow, identify what is missing, and propose the required design, implementation changes, and tests. Wait for my approval before implementing. Verify the final implementation with focused tests and Ruff.

**Answer:** The AI proposed an Observer-based, event-driven Notifications design using asynchronous messaging, SMS/PUSH delivery, message templates, and retry handling. The design was refined later to align with the project's RabbitMQ-based event-driven architecture.

## Critique of the Answer
The initial proposal was too general: it did not make the RabbitMQ event flow and the responsibilities of the publisher, consumer, and Observer sufficiently clear. It was refined to use RabbitMQ for asynchronous event delivery, connect the notification handler to the incoming payment events, and keep notification delivery separate from payment processing. The refinement also needed to preserve the existing payment-event contract for other consumers.

## Final Code
The implemented runtime flow is:

`PaymentService` → `RabbitMQEventPublisher` → RabbitMQ (`payment.events`) → `notifications.queue` → RabbitMQ Consumer → `NotificationObserver` → `NotificationService`.

```python
class NotificationObserver:
    """Observes payment outcome events and handles notifications."""

    def __init__(self, notification_service: NotificationService) -> None:
        self.notification_service = notification_service

    def handle(self, event: PaymentEvent) -> None:
        self.notification_service.handle_event(event)
```

The RabbitMQ consumer deserializes each message, creates the Observer, calls `observer.handle(event)`, and acknowledges the message after successful processing. The Notification Service creates and delivers the SMS/PUSH notifications and manages their delivery status and retries.

## Pattern-to-Folder Mapping

| Design pattern | Repository folder(s) |
|---|---|
| Observer | `app/modules/notifications/`, `app/modules/payments/`, `app/shared/ports/` |
| Strategy | `app/modules/fees/` |
| Chain of Responsibility | `app/modules/fraud/` |
| State | `app/modules/payments/` |
| Command | `app/modules/payments/` |
