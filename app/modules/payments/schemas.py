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
    biller_id: str
    service_id: str
    customer_inputs: dict[str, Any]
    bill_amount: Decimal
    service_fee: Decimal
    total_amount: Decimal


class PayBillRequest(BaseModel):
    customer_id: str
    biller_id: str
    service_id: str
    customer_inputs: dict[str, Any]
    bill_amount: Decimal
    total_amount: Decimal
    agent_id: str | None = None


class StateHistoryItem(BaseModel):
    from_state: str | None
    to_state: str
    reason: str
    triggered_by: str
    changed_at: datetime


class CallbackLogItem(BaseModel):
    external_ref: str
    raw_status: str
    is_duplicate: bool
    is_conflicting: bool
    received_at: datetime


class PaymentResponse(BaseModel):
    reference: str
    state: str
    bill_amount: Decimal
    service_fee: Decimal
    total_amount: Decimal
    agent_commission: Decimal
    failure_reason: str | None = None
    created_at: datetime


class SupportPaymentDetailResponse(PaymentResponse):
    customer_id: str
    agent_id: str | None
    biller_id: str
    service_id: str
    customer_inputs: dict[str, Any] = {}
    retry_count: int
    unknown_since: datetime | None = None
    has_conflicting_callback: bool = False
    state_history: list[StateHistoryItem]
    callbacks: list[CallbackLogItem] = []


class PaymentSearchResponse(BaseModel):
    total: int
    items: list[PaymentResponse]
