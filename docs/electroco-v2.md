# ElectroCo API V2 Integration

## 1. Overview

ElectroCo V2 is implemented using a separate `ElectroCoV2Adapter`.
The existing V1 adapter remains available and unchanged.

Both adapters implement the shared `BillerPort` interface.

## 2. API Version Selection

The factory selects the adapter using the deployment environment variable:

| Configuration | Adapter |
|---|---|
| `ELECTROCO_API_VERSION=1` | ElectroCoAdapter |
| `ELECTROCO_API_VERSION=2` | ElectroCoV2Adapter |

If the variable is not set, V1 is selected by default.

This environment variable is the deployment mapping for
the assignment's `electroco.api_version` setting.

## 3. Signing Configuration

V2 requires the environment variable `ELECTROCO_V2_SIGNING_SECRET`.

The secret must not be hardcoded or committed to source control.

Every V2 request is signed using HMAC-SHA256.

Header: `X-ElectroCo-Signature`

Canonical signing message:

`HTTP_METHOD + "\n" + REQUEST_PATH + "\n" + JSON_BODY`

JSON bodies use sorted keys and compact separators.
GET requests use an empty body.

## 4. Amount Conversion

PayLink uses EGP internally. ElectroCo V2 uses piasters.

- 1 EGP = 100 piasters.
- EGP to piasters conversion occurs at the adapter boundary.
- Piasters to EGP conversion occurs when parsing inquiry responses.
- Decimal is used for monetary calculations; floats are not used.

## 5. V2 Field Mapping

| V1 field | V2 field |
|---|---|
| `meter_number` | `account_number` |
| `payment_ref` | `client_reference` |
| `amount` | `amount_piasters` |
| `biller_ref` | `provider_reference` |
| `status` | `payment_status` |

## 6. Mock Endpoints

| Method | Endpoint |
|---|---|
| POST | `/v2/inquire` |
| POST | `/v2/pay` |
| GET | `/v2/status/{client_reference}` |

The mock validates request signatures and preserves the existing V1 endpoints.

## 7. Testing

V2 tests cover:

- EGP to piasters conversion.
- Inquiry response conversion.
- Payment request signing.
- Status request signing.
- Missing signing secret.

End-to-end testing is performed against the local ElectroCo mock server.
