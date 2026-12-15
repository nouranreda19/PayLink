from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class SettlementFileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    biller_id: str
    settlement_date: date
    file_name: str
    uploaded_at: datetime


class ReconciliationItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    settlement_file_id: str
    payment_id: str | None
    payment_reference: str
    file_amount: Decimal | None
    file_status: str | None
    paylink_state: str | None
    resolution_status: str
    notes: str | None


class ReconciliationReportResponse(BaseModel):
    settlement_file_id: str
    biller_id: str
    settlement_date: date
    file_name: str
    total_payments: int
    matched: int
    discrepancies: int
    status_counts: dict[str, int]
    items: list[ReconciliationItemResponse]