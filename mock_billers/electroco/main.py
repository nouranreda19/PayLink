import asyncio
from decimal import Decimal
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="ElectroCo Mock Server")


class BehaviorConfig(BaseModel):
    mode: Literal["ok", "fail", "slow"] = "ok"
    delay_ms: int = Field(default=0, ge=0)
    error_code: str = "ELECTROCO_ERROR"


behavior = BehaviorConfig()

# Temporary storage for simulated payment results
payment_records: dict[str, dict] = {}


class InquiryRequest(BaseModel):
    meter_number: str


class PaymentRequest(BaseModel):
    payment_ref: str
    meter_number: str
    amount: Decimal = Field(gt=0)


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

    # Save the payment result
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