from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.modules.accounts_wallet.models import User
from app.modules.reporting.repository import DailyTotalsRepository
from app.modules.reporting.schemas import DailyTotalsResponse
from app.modules.reporting.service import DailyTotalsService
from app.shared.database import get_db
from app.shared.security.dependencies import require_roles

router = APIRouter(
    prefix="/api/v1/reports",
    tags=["reporting"],
)

admin_only = require_roles("ADMIN")

AdminDependency = Annotated[User, Depends(admin_only)]
DatabaseDependency = Annotated[Session, Depends(get_db)]


@router.get(
    "/daily-totals",
    response_model=DailyTotalsResponse,
    summary="View daily totals",
    description=(
        "Return completed payment totals, earned fees, "
        "paid commissions and failures by biller "
        "for a Cairo calendar day."
    ),
)
def get_daily_totals(
    report_date: date,
    db: DatabaseDependency,
    admin: AdminDependency,
):
    repository = DailyTotalsRepository(db)
    service = DailyTotalsService(repository)

    return service.get_daily_totals(report_date)