from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class BillerFailureResponse(BaseModel):
    biller_id: str
    biller_code: str
    biller_name: str
    failure_count: int


class DailyTotalsResponse(BaseModel):
    date: date
    payment_count: int
    payment_amount: Decimal
    fees_earned: Decimal
    commissions_paid: Decimal
    total_failures: int
    failures_by_biller: list[BillerFailureResponse]