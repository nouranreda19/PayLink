# PayLink Design Patterns: Adapter and Factory

## 1. Adapter Pattern

### Problem
PayLink integrates with billers that use different APIs, protocols, request formats, response formats, and payment flows. The payment service should not need to understand each provider's implementation.

### Solution
The Adapter pattern provides a common interface through `BillerPort`. Each provider-specific adapter translates PayLink operations into the format required by its biller and normalizes the results.

### Actual PayLink Implementation

**Common interface:** `app/shared/ports/biller_port.py`

`BillerPort` defines three operations:
- `inquire()` – retrieve the amount due.
- `pay()` – submit a payment.
- `query_status()` – retrieve the status of a previous payment.

**Concrete adapters:**
- `ElectroCoAdapter`
- `ElectroCoV2Adapter`
- `AquaCoAdapter`
- `TopUpNetAdapter`
- `DummyBillerAdapter`

Each adapter handles the relevant provider-specific communication while returning PayLink's shared result types.

### Examples
- AquaCo uses SOAP/XML communication.
- ElectroCo has separate V1 and V2 adapters.
- TopUpNet supports asynchronous payment acceptance and callback processing.

### Benefits
- Keeps provider-specific communication outside the payment service.
- Allows billers to share one application-level interface.
- Makes it easier to add or replace biller integrations.
- Supports independent testing of each adapter.

---

## 2. Factory Pattern

### Problem
The application needs to choose the correct biller adapter based on the biller code. ElectroCo also has multiple API versions.

### Solution
The Factory pattern centralizes adapter selection and creation in one component instead of spreading provider-selection conditions throughout the application.

### Actual PayLink Implementation

**File:** `app/integrations/billers/factory.py`

**Class:** `BillerFactory`

**Method:** `create(biller_code: str) -> BillerPort`

The factory:
1. Normalizes the biller code using `strip()` and `upper()`.
2. Checks the requested biller.
3. For `ELECTRO_CO`, reads `ELECTROCO_API_VERSION` from the environment:
   - Version `1` creates `ElectroCoAdapter`.
   - Version `2` creates `ElectroCoV2Adapter`.
   - Unsupported versions raise `ValueError`.
4. Selects the matching adapter for `AQUA_CO`, `TOPUP_NET`, or `DUMMY_CO`.
5. Raises `ValueError` for unsupported biller codes.

### Benefits
- Centralizes adapter selection.
- Avoids duplicating provider-selection logic.
- Makes adding another biller more organized.
- Returns the common `BillerPort` type to the caller.

---

## 3. How the Patterns Work Together

The Factory selects the concrete adapter, and the Adapter translates the provider-specific communication into the common PayLink interface.

| Component | Responsibility |
|---|---|
| `BillerPort` | Defines the common biller contract. |
| Concrete adapters | Implement provider-specific communication. |
| `BillerFactory` | Selects and creates the appropriate adapter. |
| Payment service | Uses the common biller interface. |

## 4. Design Decision

Using both patterns separates two responsibilities:

- Adapter: how PayLink communicates with a particular biller.
- Factory: which biller adapter PayLink should use.

This separation reduces coupling between payment processing and external biller integrations and makes the system easier to extend.

## 5. Source Code References

- `app/shared/ports/biller_port.py`
- `app/integrations/billers/factory.py`
- `app/integrations/billers/electroco.py`
- `app/integrations/billers/electroco_v2.py`
- `app/integrations/billers/aquaco.py`
- `app/integrations/billers/topupnet.py`
- `app/integrations/billers/dummy.py`
