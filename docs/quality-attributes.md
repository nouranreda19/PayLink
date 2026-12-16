# PayLink — Architecture Quality Attributes

**Phase 2 | Quality lead: Sama Hany**

PayLink is a FastAPI modular monolith using SQLAlchemy and SQL Server. Accounts & Wallet, Payments, Catalog, Biller Integration, Fees & Commissions, Fraud, Audit and Reporting share the application while ports/adapters separate responsibilities. RabbitMQ and separate Notifications and Reconciliation workers isolate selected background tasks. Compared with microservices, this simplifies transactions and deployment but retains shared infrastructure.

## Performance

SQL aggregation supports fraud limits and daily totals without loading full histories. Wallet row locks protect balance updates; payment-resolution locks serialize competing resolution paths. Background notification delivery and settlement processing are outside the payment request.

**Trade-offs:** Synchronous biller calls, queries and lock contention affect latency. Payment event publication opens a synchronous RabbitMQ connection; rejection publication may run while holding the wallet lock. Fraud checks and wallet holds are coordinated by an in-process lock rather than cross-instance synchronization, so horizontally scaled instances could race on fraud limits. The per-wallet lock registry also has no eviction mechanism. NFR-2 (100 payments/second for one minute, under 1% errors) requires measured load-test results; correctness tests do not establish throughput.

## Availability

Adapters isolate biller failures. Idempotency, held funds for Unknown payments, callbacks, retries and settlement resolution protect payment outcomes. Provider-level notification retries, durable queues, acknowledgements, reconciliation dead-letter routing and nightly scheduling support asynchronous recovery.

**Evidence and trade-offs:** In a manual Docker scheduler test on 2026-12-16, an initial run failed on missing CSV files; a subsequent run returned `total=3, processed=3, failed=0`, followed by `total=0, processed=0, failed=0` (both latter runs exited 0). These are recorded terminal observations, not a formal cross-biller outage test (NFR-3). The single database/broker remain failure points. Payment publication fallback logs failures and retains events only in process memory; consumers may not receive them. Crashes between commits, publication and markers can lose or repeat events. An outbox and infrastructure redundancy would improve resilience.

## Modifiability

WalletPort, BillerPort, FeePort and FraudPort isolate orchestration from implementations. Adapter/Factory isolate protocols; Strategy separates fee algorithms; Chain of Responsibility separates fraud rules; State/Command organize payment lifecycles; Observer separates notification reactions. Catalog/fee data and fraud limits are database-configurable; the commission rate uses the `AGENT_COMMISSION_RATE` environment variable.

**Evidence and trade-offs:** ElectroCo v2 performs piaster conversion, mapping and signing within its adapter. Hard case #8 ([2f619d2](https://github.com/nouranreda19/PayLink/commit/2f619d2c739ee7e2eb9f77f123652b2abd04902b)) changed `dummy.py`, `dummy_config.py`, `factory.py` under biller integration, `.env.example` and `tests/integrations/test_dummy_biller.py`; no unrelated application module changed (NFR-4). New algorithms/adapters still require selection-branch changes; shared schemas and event contracts require coordination.

**Verification:** The SQL Server-backed GitHub Actions run reported **586 passed, 3 warnings**, **90.05% domain-logic statement coverage** (required threshold: 70.1%), successful Ruff checks and a successful Docker image build. No tests were skipped in that run. See [CI run 49877056176](https://github.com/nouranreda19/PayLink/actions/runs/49877056176). This domain coverage is not whole-application coverage.
