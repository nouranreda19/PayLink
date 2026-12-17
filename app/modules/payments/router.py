import hashlib
import hmac
import json
import os
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel

from app.integrations.billers.topupnet import TopUpNetAdapter
from app.modules.payments.commands import (
    HandleBillerCallbackCommand,
    PaymentCommandInvoker,
)
from app.modules.payments.schemas import (
    InquiryRequest,
    InquiryResponse,
    PayBillRequest,
    PaymentResponse,
    PaymentSearchResponse,
    SupportPaymentDetailResponse,
)
from app.modules.payments.service import (
    AmountMismatchError,
    IdempotencyConflictError,
    PaymentNotFoundError,
    PaymentService,
)
from app.shared.ports.biller_port import (
    BillerError,
    BillerUnavailableError,
)
from app.shared.ports.catalog_port import CatalogValidationError
from app.shared.ports.wallet_port import InsufficientFundsError, WalletNotFoundError
from app.shared.security.dependencies import get_current_user

router = APIRouter(prefix="/api/v1/payments", tags=["payments"])


class BillerCallbackPayload(BaseModel):
    payment_ref: str
    status: str
    biller_ref: str | None = None
    reason: str | None = None
    message: str | None = None
    error_code: str | None = None


def verify_topupnet_callback(
    biller_code: str,
    payload: dict,
    signature: str | None,
) -> bool:
    """Verify the HMAC-SHA256 signature sent by TopUpNet."""

    if biller_code.upper() != "TOPUP_NET":
        return False

    secret = os.getenv("TOPUP_NET_CALLBACK_SECRET")

    if not secret or not signature:
        return False

    body = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
    )

    path = f"/api/v1/payments/callbacks/{biller_code}"
    message = f"POST\n{path}\n{body}"

    expected = hmac.new(
        secret.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(expected, signature)


def get_payment_service() -> PaymentService:
    """Dependency placeholder overridden in app/main.py and tests."""
    raise RuntimeError("PaymentService dependency is not configured.")


@router.post("/inquire", response_model=InquiryResponse)
def inquire_bill(
    req: InquiryRequest,
    service: Annotated[PaymentService, Depends(get_payment_service)],
) -> InquiryResponse:
    try:
        return service.inquire_bill(req)
    except CatalogValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        )
    except BillerUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        )
    except BillerError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))


@router.post(
    "/pay", response_model=PaymentResponse, status_code=status.HTTP_201_CREATED
)
def pay_bill(
    req: PayBillRequest,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
    service: Annotated[PaymentService, Depends(get_payment_service)],
) -> PaymentResponse:
    if not idempotency_key.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key header cannot be blank.",
        )
    try:
        return service.pay_bill(idempotency_key=idempotency_key, req=req)
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except (CatalogValidationError, AmountMismatchError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        )
    except WalletNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except InsufficientFundsError as exc:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED, detail=str(exc)
        )


@router.post("/callbacks/{biller_code}", response_model=PaymentResponse)
def handle_biller_callback(
    biller_code: str,
    payload: BillerCallbackPayload,
    service: Annotated[PaymentService, Depends(get_payment_service)],
    signature: Annotated[
        str | None,
        Header(alias="X-TopUpNet-Signature"),
    ] = None,
) -> PaymentResponse:
    raw_dict = payload.model_dump(mode="json", exclude_unset=True)

    if not verify_topupnet_callback(
        biller_code,
        raw_dict,
        signature,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing biller callback signature.",
        )

    try:
        normalized = TopUpNetAdapter.normalize_callback(raw_dict)
        HandleBillerCallbackCommand(
            service=service,
            payment_ref=payload.payment_ref,
            status=normalized.status,
            external_ref=normalized.biller_ref or "",
            payload_json=raw_dict,
            reason=normalized.reason,
        ).execute()
        detail = service.get_payment_detail(payload.payment_ref)
        return PaymentResponse(
            reference=detail.reference,
            state=detail.state,
            bill_amount=detail.bill_amount,
            service_fee=detail.service_fee,
            total_amount=detail.total_amount,
            agent_commission=detail.agent_commission,
            failure_reason=detail.failure_reason,
            created_at=detail.created_at,
        )
    except PaymentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.post("/tasks/run-due")
def run_due_payment_tasks(
    service: Annotated[PaymentService, Depends(get_payment_service)],
) -> dict[str, int]:
    processed = PaymentCommandInvoker(service).run_due_tasks()
    return {"processed": processed}


@router.get("/search", response_model=PaymentSearchResponse)
def search_payments(
    service: Annotated[PaymentService, Depends(get_payment_service)],
    current_user: Annotated[dict, Depends(get_current_user)],
    reference: Annotated[str | None, Query()] = None,
    customer_id: Annotated[str | None, Query()] = None,
    agent_id: Annotated[str | None, Query()] = None,
    state: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> PaymentSearchResponse:
    role = str(current_user.get("role", "")).lower()
    user_id = str(current_user.get("id") or current_user.get("sub", ""))

    # لو عميل عادي (مش admin ولا support): يشوف مدفوعاته هو فقط
    if role not in ("admin", "support"):
        if customer_id and customer_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not authorized to view other customers' payments.",
            )
        customer_id = user_id

    return service.search_payments(
        reference=reference,
        customer_id=customer_id,
        agent_id=agent_id,
        state=state,
        limit=limit,
    )


@router.get("/{reference}", response_model=SupportPaymentDetailResponse)
def get_payment_detail(
    reference: str,
    service: Annotated[PaymentService, Depends(get_payment_service)],
    current_user: Annotated[dict, Depends(get_current_user)],
) -> SupportPaymentDetailResponse:
    try:
        detail = service.get_payment_detail(reference)
    except PaymentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))

    role = str(current_user.get("role", "")).lower()
    user_id = str(current_user.get("id") or current_user.get("sub", ""))

    # التحقق من الملكية أو الصلاحية (Admin / Support)
    owner_id = str(getattr(detail, "customer_id", "") or "")
    if role not in ("admin", "support") and owner_id and owner_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to access this payment.",
        )

    return detail