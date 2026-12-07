from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel


class InquiryRequest(BaseModel):
    customer_id: str
    biller_id: str
    service_id: str
    input_fields: dict[str, Any]


class InquiryResponse(BaseModel):
    inquiry_id: str
    bill_amount: Decimal
    fee_amount: Decimal
    total_amount: Decimal


class PayBillRequest(BaseModel):
    inquiry_id: str
    customer_id: str
    wallet_id: str
    amount: Decimal
    agent_id: str | None = None
    agent_wallet_id: str | None = None


class StateHistoryItem(BaseModel):
    from_state: str
    to_state: str
    reason: str
    created_at: datetime


class PaymentResponse(BaseModel):
    reference: str
    status: str
    bill_amount: Decimal
    fee_amount: Decimal
    total_amount: Decimal
    commission_amount: Decimal
    failure_reason: str | None = None
    biller_ref: str | None = None
    created_at: datetime


class SupportPaymentDetailResponse(PaymentResponse):
    customer_id: str
    agent_id: str | None
    biller_code: str
    retry_count: int
    state_history: list[StateHistoryItem]
