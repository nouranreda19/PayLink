# ADR: Event-Driven Notifications with RabbitMQ

- **Status:** Implemented
- **Decision area:** Notifications and inter-module communication
- **Scope:** PayLink Phase 2

## Context

Payment Processing must notify customers when a payment completes, fails, or is rejected. The notification provider may be unavailable or slow. Calling notification providers synchronously inside the payment request would couple payment processing to external delivery and could make notification outages affect the payment flow.

The project requires Notifications to evolve to an event-driven or service-based style in Phase 2. The functional requirements include SMS and PUSH notifications for successful and failed payments (FR-22), and retrying failed notifications until the configured retry limit is exhausted (FR-23). The module brief also lists SMS, email, PUSH, message templates, and retry support.

## Decision

Use RabbitMQ as the asynchronous event broker between Payment Processing and the Notifications worker.

1. Payment Processing publishes a payment-outcome event to the durable topic exchange `payment.events`.
2. The `notifications.queue` durable queue is bound to the routing keys:
   - `payment.completed`
   - `payment.failed`
   - `payment.rejected`
3. A separately runnable `notifications-worker` consumes that queue in Docker Compose.
4. The worker deserializes the event, passes it to the notification observer, and the observer delegates to `NotificationService`.
5. `NotificationService` creates one notification record per configured channel, resolves the recipient, calls the channel provider, and persists the delivery status and retry metadata.
6. The consumer acknowledges a successfully processed message. Invalid messages are rejected without requeue; unexpected processing failures are negatively acknowledged with requeue enabled.
7. Delivery retries are handled independently from RabbitMQ redelivery. The retry scheduler periodically queries persisted FAILED notification records and retries only records whose retry interval has elapsed. Successful delivery stops retries; exhausted retries end in `UNDELIVERED`.

The Notifications module owns notification records and delivery state. Payment Processing remains the owner of payment state. RabbitMQ transports events but does not own either module's business data.

## Event contract

The payment event envelope carries the event type, stable event ID, payment ID, customer/user ID, and payment reference. Failure events additionally carry a reason and whether the held funds were returned. Rejection events carry a reason and whether funds were held.

The stable `(event_id, channel)` identity and database uniqueness constraint prevent the same event/channel notification from being created and delivered twice when a message is redelivered. The consumer's ACK/NACK behavior and notification idempotency are intentionally separate concerns.

## Architecture flow

```mermaid
flowchart TD
    PS[PaymentService] --> EP[Payment Event Publisher]
    EP -->|payment.events topic exchange| RMQ[(RabbitMQ)]
    RMQ -->|payment.completed / payment.failed / payment.rejected| Q[notifications.queue]
    Q --> W[notifications-worker]
    W --> D[Event Deserializer]
    D --> O[NotificationObserver]
    O --> NS[NotificationService]
    NS --> NR[NotificationRepository]
    NR <--> DB[(PayLink Database)]
    NS --> SMS[SMS Provider]
    NS --> PUSH[Push Provider]
    NS --> EMAIL[Email Provider]
    W -->|ACK after successful processing| Q
    W -->|NACK: invalid or failed processing| Q
    RS[Retry Scheduler] --> NR
    RS --> NS
```

## Alternatives considered

### Synchronous call from Payment Processing to Notifications

- **Advantages:** fewer moving parts and immediate result handling.
- **Disadvantages:** couples payment processing to notification latency and provider availability; makes independent scaling and retry handling harder.

### In-process observer only

- **Advantages:** simple and fast within one application process.
- **Disadvantages:** an in-memory event is not a durable boundary between independently running components; process failure can lose work and the notification module cannot be operated independently.

### RabbitMQ queue (selected)

- **Advantages:** durable exchange/queue topology, persistent messages, delivery confirmation, independent worker lifecycle, and asynchronous failure isolation.
- **Trade-offs:** eventual rather than immediate delivery, broker and worker operations to monitor, and the need for idempotent consumers because messages may be redelivered.

## Consequences

### Positive

- A notification provider outage does not need to change the payment's business state.
- Notifications can be processed and retried independently from the payment request.
- The worker can be restarted or scaled separately from the API application.
- Persisted notification status provides a record of delivery attempts and terminal outcomes.
- Duplicate event delivery is handled through the event/channel uniqueness rule.

### Trade-offs and known limitations

- Customer notifications are eventually delivered; they are not guaranteed to be delivered in the same request as the payment.
- RabbitMQ, the worker, and the database add operational components that need health checks and monitoring.
- Current provider implementations used in automated and manual tests are Mock Providers. The tests demonstrate wiring, persistence, failure handling, and retry behavior; they do not demonstrate live SMS gateway, device push-token, or SMTP delivery.
- The mock PUSH recipient is the user ID. A production push provider will require registered device tokens and token lifecycle handling.
- The publisher's broker-failure fallback configuration must be reviewed for deployment: a no-op/in-memory fallback is not equivalent to durable broker delivery. Production operation should fail visibly or persist an outbox event when RabbitMQ is unavailable.

## Verification

The implementation is verified by the Notifications unit tests for event deserialization, observer dispatch, provider behavior, retry scheduling, failure handling, and duplicate prevention. A Docker-based smoke test also published a payment event to `payment.events` and verified the resulting SMS, PUSH, and Email records and their delivery statuses in the PayLink database.

## References

- PayLink Year Work Project – Student Brief, Sections 2.6, 2.7, 3.1, 3.2 (FR-22 and FR-23), and 3.4.
- `rabbitmq/definitions.json`
- `compose.yaml` (`notifications-worker` service)
- `app/modules/notifications/service/rabbitmq_consumer.py`
- `app/modules/notifications/service/notification_observer.py`
- `app/modules/notifications/service/notification_service.py`
- `app/modules/notifications/repo/notification_repository.py`
