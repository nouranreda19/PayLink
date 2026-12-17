# ADR-001: Modular Monolith with Event-Driven Workers

**Status:** Accepted

## Context

PayLink contains several business modules: Accounts and Wallet, Biller Catalog, Payment Processing, Biller Integration, Fees and Commissions, Fraud, Audit, Notifications, and Reconciliation.

The system needs clear module boundaries, reliable financial transactions, independent background processing, and straightforward local deployment using Docker Compose.

Three architectural options were considered.

## Options Considered

### Option 1: Modular Monolith

All core business modules run inside one application while maintaining separate responsibilities and shared interfaces.

**Advantages:**
- Simple deployment and local development.
- Easier database transactions across core modules.
- Lower infrastructure and operational complexity.
- Clear boundaries can be maintained through ports and adapters.

**Disadvantages:**
- Core modules share one application deployment.
- Poor module boundaries could create tight coupling.
- Scaling individual core modules independently is limited.

### Option 2: Microservices Architecture

Each business module runs as an independently deployed service.

**Advantages:**
- Independent deployment and scaling.
- Strong service-level isolation.
- Teams can evolve services independently.

**Disadvantages:**
- More infrastructure and operational complexity.
- Network communication introduces additional failure points.
- Distributed transactions and data consistency become harder.
- More difficult local development and debugging.

### Option 3: Fully Synchronous Monolith

All modules run in one application and communicate through direct synchronous calls.

**Advantages:**
- Simple request flow.
- Straightforward debugging.
- No message broker required.

**Disadvantages:**
- Slow background operations can affect request processing.
- Notification and reconciliation workloads remain coupled to synchronous execution.
- Temporary failures in background operations can affect other workflows.

## Decision

PayLink uses a **Modular Monolith with Event-Driven Workers**.

Core business modules run in the FastAPI application and communicate through defined ports and interfaces.

Notifications and Reconciliation use RabbitMQ to process asynchronous events through separately deployed workers.

Docker Compose runs the application, SQL Server, RabbitMQ, mock billers, and background workers.

## Consequences

**Positive:**
- Core payment operations retain straightforward transactional consistency.
- Module responsibilities remain separated.
- Notifications and reconciliation can run independently.
- The system is simpler to deploy than a full microservices architecture.

**Trade-offs:**
- Core application modules cannot be scaled independently.
- SQL Server and RabbitMQ remain infrastructure dependencies.
- Event delivery requires acknowledgement, retry, and idempotency handling.
- Transactional outbox and infrastructure redundancy remain possible future improvements.
