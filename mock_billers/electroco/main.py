
import asyncio
import hashlib
import hmac
import json
import os
from decimal import Decimal
from typing import Any, Literal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="ElectroCo Mock Server")


class BehaviorConfig(BaseModel):
    mode: Literal["ok", "fail", "slow"] = "ok"
    delay_ms: int = Field(default=0, ge=0)
    error_code: str = "ELECTROCO_ERROR"


behavior = BehaviorConfig()

# Temporary storage for simulated payment results
payment_records: dict[str, dict[str, Any]] = {}


# -------------------------
# V1 request models
# -------------------------

class InquiryRequest(BaseModel):
    meter_number: str


class PaymentRequest(BaseModel):
    payment_ref: str
    meter_number: str
    amount: Decimal = Field(gt=0)


# -------------------------
# V2 request models
# -------------------------

class V2InquiryRequest(BaseModel):
    account_number: str


class V2PaymentRequest(BaseModel):
    client_reference: str
    account_number: str
    amount_piasters: int = Field(gt=0)


@app.post("/admin/behavior")
def set_behavior(config: BehaviorConfig):
    global behavior
    behavior = config
    return {"message": "Behavior updated", "behavior": behavior}


async def apply_behavior():
    if behavior.mode == "slow":
        await asyncio.sleep(behavior.delay_ms / 1000)

    if behavior.mode == "fail":
        raise HTTPException(
            status_code=502,
            detail={
                "error_code": behavior.error_code,
                "message": "ElectroCo simulated a failure",
            },
        )


# -------------------------
# V2 signature verification
# -------------------------

def verify_v2_signature(
    method: str,
    path: str,
    payload: dict[str, Any] | None,
    signature: str | None,
):
    secret = os.getenv("ELECTROCO_V2_SIGNING_SECRET")

    if not secret:
        raise HTTPException(
            status_code=500,
            detail="ElectroCo V2 signing secret is not configured",
        )

    if not signature:
        raise HTTPException(
            status_code=401,
            detail="Missing ElectroCo V2 signature",
        )

    body = (
        json.dumps(payload, sort_keys=True, separators=(",", ":"))
        if payload is not None
        else ""
    )

    message = f"{method.upper()}\n{path}\n{body}"

    expected_signature = hmac.new(
        secret.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected_signature, signature):
        raise HTTPException(
            status_code=401,
            detail="Invalid ElectroCo V2 signature",
        )


# -------------------------
# V1 endpoints — unchanged
# -------------------------

@app.post("/inquire")
async def inquire_bill(request: InquiryRequest):
    await apply_behavior()

    return {
        "meter_number": request.meter_number,
        "bill_amount": "250.00",
        "status": "FOUND",
    }


@app.post("/pay")
async def pay_bill(request: PaymentRequest):
    await apply_behavior()

    result = {
        "payment_ref": request.payment_ref,
        "biller_ref": f"ECO-{request.payment_ref}",
        "amount": str(request.amount),
        "status": "CONFIRMED",
    }

    payment_records[request.payment_ref] = result

    return result


@app.get("/status/{payment_ref}")
async def query_payment_status(payment_ref: str):
    await apply_behavior()

    payment = payment_records.get(payment_ref)

    if payment is None:
        raise HTTPException(
            status_code=404,
            detail="Payment not found",
        )

    return payment


# -------------------------
# V2 endpoints
# -------------------------

@app.post("/v2/inquire")
async def v2_inquire_bill(
    request: V2InquiryRequest,
    signature: str | None = Header(
        default=None,
        alias="X-ElectroCo-Signature",
    ),
):
    payload = request.model_dump()

    verify_v2_signature(
        "POST",
        "/v2/inquire",
        payload,
        signature,
    )

    await apply_behavior()

    return {
        "account_number": request.account_number,
        "due_amount_piasters": 25000,
        "payment_status": "FOUND",
    }


@app.post("/v2/pay")
async def v2_pay_bill(
    request: V2PaymentRequest,
    signature: str | None = Header(
        default=None,
        alias="X-ElectroCo-Signature",
    ),
):
    payload = request.model_dump()

    verify_v2_signature(
        "POST",
        "/v2/pay",
        payload,
        signature,
    )

    await apply_behavior()

    result = {
        "client_reference": request.client_reference,
        "provider_reference": f"ECO-V2-{request.client_reference}",
        "account_number": request.account_number,
        "amount_piasters": request.amount_piasters,
        "payment_status": "CONFIRMED",
    }

    payment_records[request.client_reference] = result

    return result


@app.get("/v2/status/{client_reference}")
async def v2_query_payment_status(
    client_reference: str,
    signature: str | None = Header(
        default=None,
        alias="X-ElectroCo-Signature",
    ),
):
    path = f"/v2/status/{client_reference}"

    verify_v2_signature(
        "GET",
        path,
        None,
        signature,
    )

    await apply_behavior()

    payment = payment_records.get(client_reference)

    if payment is None:
        raise HTTPException(
            status_code=404,
            detail="Payment not found",
        )

    return payment
