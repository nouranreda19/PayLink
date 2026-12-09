
import asyncio
from decimal import Decimal
from typing import Literal

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException
from pydantic import BaseModel, Field, HttpUrl


app = FastAPI(title="TopUpNet Mock Server")


# --------------------------------------------------
# 1. MOCK SERVER CONFIGURATION
# --------------------------------------------------

class BehaviorConfig(BaseModel):
    # The result TopUpNet will send in its callback.
    callback_status: Literal["success", "failed"] = "success"

    # Simulate the callback arriving minutes later.
    # Set a smaller value during testing.
    callback_delay_seconds: int = Field(default=120, ge=0)


behavior = BehaviorConfig()

# Store simulated payment information.
payment_records: dict[str, dict] = {}


# --------------------------------------------------
# 2. REQUEST AND RESPONSE MODELS
# --------------------------------------------------

class TopUpRequest(BaseModel):
    payment_ref: str
    phone_number: str
    amount: Decimal = Field(gt=0, allow_inf_nan=False)
    callback_url: HttpUrl


# --------------------------------------------------
# 3. BUILD THE CALLBACK PAYLOAD
# --------------------------------------------------

def build_callback(payment_ref: str) -> dict:
    payment = payment_records[payment_ref]

    is_success = payment["callback_status"] == "success"

    return {
        "payment_ref": payment_ref,
        "biller_ref": payment["biller_ref"],
        "status": "CONFIRMED" if is_success else "REFUSED",
        "reason": None if is_success else "Top-up was unsuccessful",
    }


# --------------------------------------------------
# 4. SEND CALLBACK TO PAYLINK
# --------------------------------------------------

async def deliver_callback(payment_ref: str) -> None:
    """Send the final result to PayLink's callback URL."""

    payment = payment_records.get(payment_ref)

    if payment is None:
        return

    callback_payload = build_callback(payment_ref)

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                payment["callback_url"],
                json=callback_payload,
            )

            response.raise_for_status()

        payment["callback_delivered"] = True
        payment["callback_error"] = None

    except httpx.HTTPError as exc:
        # Keep the error for inspection.
        # We do not change the payment result here.
        payment["callback_delivered"] = False
        payment["callback_error"] = str(exc)


async def deliver_callback_after_delay(payment_ref: str) -> None:
    """Wait before sending the asynchronous callback."""

    delay = payment_records[payment_ref]["callback_delay_seconds"]

    await asyncio.sleep(delay)

    await deliver_callback(payment_ref)


# --------------------------------------------------
# 5. CHANGE MOCK SERVER BEHAVIOR
# --------------------------------------------------

@app.post("/admin/behavior")
def set_behavior(config: BehaviorConfig):
    """Configure the callback result and delivery delay."""

    global behavior

    behavior = config

    return {
        "message": "TopUpNet behavior updated",
        "behavior": behavior,
    }


# --------------------------------------------------
# 6. RECEIVE A TOP-UP PAYMENT REQUEST
# --------------------------------------------------

@app.post("/topup")
def create_topup(
    request: TopUpRequest,
    background_tasks: BackgroundTasks,
):
    """
    Accept a top-up request immediately.

    The final result is delivered later through
    the callback URL.
    """

    payment_ref = request.payment_ref

    # Avoid scheduling a second callback for the same
    # reference in this mock server.
    if payment_ref in payment_records:
        existing = payment_records[payment_ref]

        return {
            "payment_ref": payment_ref,
            "biller_ref": existing["biller_ref"],
            "status": "accepted",
        }

    biller_ref = f"TOPUP-{payment_ref}"

    # Save the payment and the behavior configuration
    # that applies to this particular request.
    payment_records[payment_ref] = {
        "payment_ref": payment_ref,
        "biller_ref": biller_ref,
        "phone_number": request.phone_number,
        "amount": str(request.amount),
        "callback_url": str(request.callback_url),
        "callback_status": behavior.callback_status,
        "callback_delay_seconds": behavior.callback_delay_seconds,
        "callback_delivered": False,
        "callback_error": None,
    }

    # Schedule the callback without making the customer
    # wait for the final result.
    background_tasks.add_task(
        deliver_callback_after_delay,
        payment_ref,
    )

    # TopUpNet responds immediately with ACCEPTED.
    return {
        "payment_ref": payment_ref,
        "biller_ref": biller_ref,
        "status": "accepted",
    }


# --------------------------------------------------
# 7. RESEND A CALLBACK FOR DUPLICATE-CALLBACK TESTS
# --------------------------------------------------

@app.post("/admin/resend-callback/{payment_ref}")
def resend_callback(
    payment_ref: str,
    background_tasks: BackgroundTasks,
):
    """Simulate TopUpNet delivering the same callback again."""

    if payment_ref not in payment_records:
        raise HTTPException(
            status_code=404,
            detail="Payment reference not found",
        )

    # Send the same callback payload again.
    background_tasks.add_task(
        deliver_callback,
        payment_ref,
    )

    return {
        "message": "Callback resend scheduled",
        "payment_ref": payment_ref,
    }


# --------------------------------------------------
# 8. INSPECT A PAYMENT (MOCK ADMIN ENDPOINT)
# --------------------------------------------------

@app.get("/admin/payments/{payment_ref}")
def get_payment(payment_ref: str):
    """Inspect a payment during development and testing."""

    payment = payment_records.get(payment_ref)

    if payment is None:
        raise HTTPException(
            status_code=404,
            detail="Payment reference not found",
        )

    return payment
