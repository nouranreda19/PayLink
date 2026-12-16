# PayLink — Architecture Quality Attributes

**Phase 2 | Quality lead: Sama Hany**

PayLink is a modular monolith built with FastAPI, SQLAlchemy and SQL Server, using shared ports and adapters to separate business responsibilities. Accounts & Wallet, Payment Processing, Biller Catalog, Biller Integration, Fees & Commissions, Fraud, Audit and Reporting operate within the application. Notifications and Reconciliation extend this architecture through RabbitMQ and separately deployed workers. Compared with a fully distributed microservice design, this retains simpler local deployment and database transactions while isolating selected background tasks.

## Performance

Payment Processing validates catalog data, calculates fees, checks fraud rules and reserves wallet funds before contacting the biller. Wallet row locks and payment-resolution locks serialize conflicting financial operations while independent requests can progress. SQL aggregation supports fraud limits and daily reporting without transferring full payment histories. Notifications and settlement processing run in separate workers, so notification delivery and reconciliation do not need to finish before the payment response.

**Trade-off and measurement:** Synchronous biller calls, database queries, lock contention and broker connection overhead can increase latency. Scaling application instances must preserve shared financial consistency. NFR-2 requires 100 payments/second for one minute against the mock billers. A dedicated load test must establish throughput, latency and server-error rate; the 586 passing automated tests are correctness evidence, not proof of that target.

## Availability

Biller-specific adapters isolate protocol differences and handle timeouts/refusals. The payment state machine preserves held funds for unresolved transactions; callbacks, retries and settlement resolution can determine the final outcome. Idempotency protects repeated requests. Notifications retry failed deliveries independently of payment completion. Durable RabbitMQ queues, acknowledgements, reconciliation dead-letter routing and nightly scheduler recovery support asynchronous work.

**Evidence and trade-off:** Automated tests cover duplicate payments, concurrent wallet holds, timeout/callback resolution, SMS outages and competing reconciliation paths. Docker recovery processed three pending files with zero failures; a repeat run found none pending. NFR-3 requires verifying that other billers remain operational during a biller outage. No cross-biller outage metric is claimed here. A single SQL Server and RabbitMQ instance remain failure points; crashes between database commits, publication and marker updates can cause lost or repeated events. Transactional outbox and infrastructure redundancy are future improvements.

## Modifiability

Shared WalletPort, BillerPort, FeePort and FraudPort contracts let payment orchestration depend on interfaces rather than provider implementations. Adapter/Factory isolate biller protocols; Strategy varies fee calculations; Chain of Responsibility extends fraud rules; State/Command organize payment transitions and resolution; Observer separates notification reactions. Catalog, fees and limits use configuration; audit and reporting remain distinct responsibilities.

**Evidence and trade-off:** ElectroCo v2 converts piasters, maps fields and signs requests within its adapter. The dummy-biller change added integration/configuration and tests without changing other application modules, supporting NFR-4. New strategies or adapters may still require registering them. Shared schemas and event contracts require coordination; the regression suite and CI coverage gate reduce change risk.
