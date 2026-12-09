
import asyncio
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as ET

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field

app = FastAPI(title="AquaCo SOAP Mock Server")


# --------------------------------------------------
# 1. SOAP AND AQUACO XML NAMESPACES
# --------------------------------------------------

SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
AQUACO_NS = "http://aquaco.paylink.local/soap"

ET.register_namespace("soap", SOAP_NS)
ET.register_namespace("aqua", AQUACO_NS)


# --------------------------------------------------
# 2. MOCK SERVER CONFIGURATION
# --------------------------------------------------

class BehaviorConfig(BaseModel):
    # Possible modes: ok, fail, slow.
    mode: str = "ok"

    # Delay in milliseconds when slow mode is enabled.
    delay_ms: int = Field(default=0, ge=0)

    # Error code returned when fail mode is enabled.
    error_code: str = "AQUACO_ERROR"


# Default behavior is normal operation.
behavior = BehaviorConfig()

# Store simulated payment results.
payment_records: dict[str, dict] = {}

# The mock bill amount used for inquiries and payments.
BILL_AMOUNT = Decimal("250.00")


# --------------------------------------------------
# 3. BUILD SOAP SUCCESS RESPONSE
# --------------------------------------------------

def soap_response(operation: str, values: dict[str, str]) -> Response:
    """Build a SOAP XML success response."""

    envelope = ET.Element(f"{{{SOAP_NS}}}Envelope")
    body = ET.SubElement(envelope, f"{{{SOAP_NS}}}Body")

    result = ET.SubElement(
        body,
        f"{{{AQUACO_NS}}}{operation}Response",
    )

    # Add all response fields to the XML.
    for key, value in values.items():
        element = ET.SubElement(
            result,
            f"{{{AQUACO_NS}}}{key}",
        )
        element.text = str(value)

    xml_content = ET.tostring(
        envelope,
        encoding="utf-8",
        xml_declaration=True,
    )

    return Response(
        content=xml_content,
        media_type="text/xml",
    )


# --------------------------------------------------
# 4. BUILD SOAP FAULT RESPONSE
# --------------------------------------------------

def soap_fault(error_code: str, message: str) -> Response:
    """Build a SOAP Fault containing an error code."""

    envelope = ET.Element(f"{{{SOAP_NS}}}Envelope")
    body = ET.SubElement(envelope, f"{{{SOAP_NS}}}Body")

    fault = ET.SubElement(body, f"{{{SOAP_NS}}}Fault")

    ET.SubElement(fault, "faultcode").text = "soap:Server"
    ET.SubElement(fault, "faultstring").text = message

    detail = ET.SubElement(fault, "detail")

    ET.SubElement(detail, "errorCode").text = error_code

    xml_content = ET.tostring(
        envelope,
        encoding="utf-8",
        xml_declaration=True,
    )

    return Response(
        content=xml_content,
        media_type="text/xml",
    )


# --------------------------------------------------
# 5. READ INCOMING SOAP REQUEST
# --------------------------------------------------

def read_operation(xml_content: bytes):
    """Extract the SOAP operation and its fields."""

    try:
        root = ET.fromstring(xml_content)

    except ET.ParseError:
        raise HTTPException(
            status_code=400,
            detail="Invalid XML",
        )

    body = root.find(f"{{{SOAP_NS}}}Body")

    if body is None or len(body) == 0:
        raise HTTPException(
            status_code=400,
            detail="Missing SOAP Body",
        )

    operation = body[0]
    fields = {}

    # Extract XML fields into a Python dictionary.
    for child in operation:
        fields[child.tag.split("}")[-1]] = child.text or ""

    return operation.tag.split("}")[-1], fields


# --------------------------------------------------
# 6. SIMULATE AQUACO BEHAVIOR
# --------------------------------------------------

async def apply_behavior():
    """Simulate normal, failed, or delayed responses."""

    # Simulate a slower AquaCo response.
    if behavior.mode == "slow":
        await asyncio.sleep(behavior.delay_ms / 1000)

    # Simulate a technical failure.
    if behavior.mode == "fail":
        return soap_fault(
            behavior.error_code,
            "AquaCo simulated a failure",
        )

    return None


# --------------------------------------------------
# 7. CHANGE MOCK SERVER BEHAVIOR
# --------------------------------------------------

@app.post("/admin/behavior")
def set_behavior(config: BehaviorConfig):
    """Allow tests to change AquaCo's behavior."""

    global behavior

    if config.mode not in {"ok", "fail", "slow"}:
        raise HTTPException(
            status_code=400,
            detail="Invalid behavior mode",
        )

    # Slow mode must simulate the required 2-4 seconds.
    if config.mode == "slow" and not 2000 <= config.delay_ms <= 4000:
        raise HTTPException(
            status_code=400,
            detail=(
                "Slow mode delay must be between "
                "2000 and 4000 milliseconds"
            ),
        )

    behavior = config

    return {
        "message": "Behavior updated",
        "behavior": behavior,
    }


# --------------------------------------------------
# 8. MAIN SOAP ENDPOINT
# --------------------------------------------------

@app.post("/soap")
async def handle_soap(request: Request):
    """Receive and process AquaCo SOAP requests."""

    xml_content = await request.body()

    operation, fields = read_operation(xml_content)

    # Apply the configured mock behavior first.
    failure = await apply_behavior()

    if failure is not None:
        return failure

    # --------------------------------------------------
    # OPERATION 1: INQUIRE ABOUT A BILL
    # --------------------------------------------------

    if operation == "InquireBill":

        account_number = fields.get("accountNumber")

        if not account_number:
            return soap_fault(
                "INVALID_ACCOUNT",
                "Account number is required",
            )

        return soap_response(
            "InquireBill",
            {
                "accountNumber": account_number,
                "billAmount": str(BILL_AMOUNT),
                "status": "FOUND",
            },
        )

    # --------------------------------------------------
    # OPERATION 2: MAKE A PAYMENT
    # --------------------------------------------------

    if operation == "PayBill":

        payment_ref = fields.get("paymentReference")
        account_number = fields.get("accountNumber")
        amount = fields.get("amount")

        # Check required fields.
        if not payment_ref or not account_number or not amount:
            return soap_fault(
                "INVALID_REQUEST",
                "Missing payment fields",
            )

        # Convert the payment amount into Decimal.
        try:
            parsed_amount = Decimal(amount)

            if not parsed_amount.is_finite() or parsed_amount <= 0:
                raise InvalidOperation

        except (InvalidOperation, ValueError):
            return soap_fault(
                "INVALID_AMOUNT",
                "Amount must be positive",
            )

        # AquaCo rejects payments above the outstanding bill.
        if parsed_amount > BILL_AMOUNT:
            return soap_fault(
                "AMOUNT_EXCEEDS_BILL",
                "Payment amount cannot exceed the outstanding bill",
            )

        # Create a successful payment record.
        result = {
            "paymentReference": payment_ref,
            "confirmationReference": f"AQUA-{payment_ref}",
            "accountNumber": account_number,
            "amount": str(parsed_amount),
            "status": "CONFIRMED",
            "errorCode": "",
        }

        payment_records[payment_ref] = result

        return soap_response("PayBill", result)

    # --------------------------------------------------
    # OPERATION 3: CHECK PAYMENT STATUS
    # --------------------------------------------------

    if operation == "QueryPaymentStatus":

        payment_ref = fields.get("paymentReference")

        if not payment_ref:
            return soap_fault(
                "INVALID_REQUEST",
                "Payment reference is required",
            )

        payment = payment_records.get(payment_ref)

        # Unknown payment reference.
        if payment is None:
            return soap_response(
                "QueryPaymentStatus",
                {
                    "paymentReference": payment_ref,
                    "status": "REFUSED",
                    "errorCode": "PAYMENT_NOT_FOUND",
                },
            )

        return soap_response(
            "QueryPaymentStatus",
            payment,
        )

    # --------------------------------------------------
    # UNKNOWN SOAP OPERATION
    # --------------------------------------------------

    return soap_fault(
        "UNKNOWN_OPERATION",
        f"Unsupported operation: {operation}",
    )
