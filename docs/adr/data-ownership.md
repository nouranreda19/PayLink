# ADR-002: Business Data Ownership

**Status:** Accepted

## Context

PayLink contains multiple business modules that use shared database infrastructure.

Without explicit ownership, modules may directly modify data belonging to other modules. This creates tight coupling, makes changes risky, and complicates consistency.

The team considered two approaches.

## Options Considered

### Option 1: Shared Data Ownership

All modules can directly read and modify the tables used by other modules.

**Advantages:**
- Simple initial implementation.
- Fewer interfaces are needed.
- Convenient for small prototypes.

**Disadvantages:**
- Strong coupling between modules.
- Changes can unintentionally affect unrelated functionality.
- Business rules can be bypassed.
- Harder to test and maintain independently.

### Option 2: Module-Level Data Ownership

Each module is responsible for its own business data and exposes operations through defined interfaces.

**Advantages:**
- Clear responsibility for business rules.
- Reduced coupling.
- Easier testing and maintenance.
- Other modules cannot bypass the owning module's operations.

**Disadvantages:**
- Requires defined interfaces.
- Some workflows need coordinated operations.
- Cross-module reporting may require queries or aggregation.

## Decision

PayLink adopts **module-level logical data ownership**.

The modules own the following business data:

| Module | Owned data |
|---|---|
| Accounts and Wallet | Users, wallets, ledger entries, and wallet holds |
| Payment Processing | Payment records, payment states, and resolution information |
| Biller Catalog | Biller and service catalog information |
| Biller Integration | Biller-specific integration configuration and adapter data |
| Fees and Commissions | Fee rules and fee calculation configuration |
| Fraud | Fraud rules, limits, and fraud evaluation data |
| Audit | Audit records and audit events |
| Notifications | Notification records, delivery status, and retry information |
| Reconciliation | Reconciliation records, settlement results, and processing status |

## Rules

1. A module must modify its own business data through its own services and interfaces.
2. Other modules must use the owning module's defined ports or services instead of directly changing its data.
3. Wallet balance changes must go through the Wallet module and its ledger operations.
4. Payment state transitions must be handled by Payment Processing.
5. Asynchronous events communicate completed business actions to Notifications and Reconciliation.
6. Database transactions must preserve financial consistency.
7. Audit information must be recorded through the Audit responsibility.

## Consequences

**Positive:**
- Clear ownership and accountability.
- Reduced coupling between modules.
- Better maintainability and testability.
- Financial rules remain controlled by the responsible modules.

**Trade-offs:**
- Interfaces must be maintained as modules evolve.
- Some cross-module workflows require coordination.
- Reporting across modules may require carefully designed queries.

Although the modules currently share SQL Server infrastructure, logical ownership is enforced through application boundaries rather than separate databases.
