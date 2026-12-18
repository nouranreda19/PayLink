
# PayLink — Architecture Quality Attributes

**Phase 2 | Quality Lead: Sama Hany**

PayLink follows a modular monolith architecture using FastAPI, SQLAlchemy
and SQL Server. Core business modules communicate through defined
interfaces, while Notifications and Reconciliation use RabbitMQ and
separately deployed background workers. This architecture balances
financial consistency, maintainability and deployment simplicity.

## Performance

Payment Processing validates customer inputs, calculates fees, performs
fraud checks and reserves wallet funds before contacting the biller.
Database aggregation supports fraud checks and daily reporting without
loading complete payment histories. Wallet, payment and settlement
locking protect conflicting financial operations. Background workers
process notifications and reconciliation independently of the payment
request.

**Evidence:** The 60-second direct mock-biller load test with 40 users
recorded a reported throughput of 193.93 requests/second, an average
response time of 67 ms, a 95th-percentile response time of 120 ms,
and zero failed requests.

**Trade-off:** Database queries, locking and synchronous biller calls
can increase response time. The load test demonstrates mock-biller
performance, not end-to-end PayLink payment throughput. Core modules
also cannot be scaled independently.

## Availability

Biller-specific adapters handle different protocols, timeouts and
refusals. The payment lifecycle keeps funds held when the result is
Unknown until a callback, retry or reconciliation confirms the outcome.
Idempotency and locking prevent repeated financial operations.
RabbitMQ, notification retries and scheduled reconciliation support
recovery from temporary failures.

**Evidence:** Automated tests cover duplicate payments, concurrent
wallet operations, callback handling, notification failures and
concurrent reconciliation. A Docker reconciliation recovery test
processed three pending files successfully, and a repeated execution
found no remaining files. A live fault-isolation test verified that
AquaCo payments continued successfully during an ElectroCo timeout.

**Trade-off:** SQL Server and RabbitMQ remain potential single points
of failure. Database commits and event publication are not fully
atomic. Transactional outbox and infrastructure redundancy are
possible future improvements.

## Modifiability

Shared ports and adapters reduce dependencies between modules.
Strategy separates fee calculation algorithms, Chain of Responsibility
organizes fraud checks, Adapter and Factory isolate biller integrations,
State and Command organize payment processing, and Observer supports
notification handling. Fees, promotions and fraud limits can be updated
through administrative APIs without redeployment.

**Evidence:** The ElectroCo v2 change was isolated within its integration
adapter. The dummy biller demonstrates that a new integration can be
added without changing unrelated business modules. The local regression
run on 17 December 2026 passed 617 tests, with 93% statement coverage
across Catalog, Fees, Fraud, Reconciliation and Reporting.
CI also enforces a domain coverage threshold of 70.1%.

**Trade-off:** Shared database schemas and interface contracts still
require coordination between modules. Adding new strategies, fraud
rules or biller adapters may require registration changes.

### Final Verification Results

| Metric | Result |
|---|---|
| Total tests passed | 621 |
| Failed tests | 0 |
| Pytest warnings | 3 |
| Domain logic coverage | 90.66% |
| Required coverage threshold | 70.1% |
| Ruff linting | Passed |
| Alembic migration head | 7d5ca06f201e |
| CI pipeline | Passed |
| Docker image build | Successful |
| Docker image publishing | Successful |
| CI image local deployment | Passed |
| Application image rollback | Passed |
| Final CI image redeployment | Passed |
| Application health check | Healthy |
| Database connectivity | Connected |

The final CI pipeline successfully passed all 621 tests
and achieved 90.66% statement coverage across the
selected domain logic components, exceeding the
required coverage threshold of 70.1%.