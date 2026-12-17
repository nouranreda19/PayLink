from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.modules.accounts_wallet.api.router import (
    admin_router,
    auth_router,
    support_router,
)
from app.modules.accounts_wallet.api.router import router as wallet_router
from app.modules.biller_catalog.router import router as catalog_router
from app.modules.fees.router import router as fees_router
from app.modules.payments.factory import create_payment_service
from app.modules.payments.router import get_payment_service
from app.modules.payments.router import router as payments_router
from app.modules.payments.service import PaymentService
from app.modules.reconciliation.router import router as reconciliation_router
from app.modules.reporting.router import router as reporting_router
from app.shared.config_router import router as config_router
from app.shared.database import get_db

app = FastAPI(title="PayLink API", version="1.0.0")


def build_payment_service(
    db=Depends(get_db),  # noqa: B008
) -> PaymentService:
    """Composition root for PaymentService."""

    return create_payment_service(db)


app.dependency_overrides[get_payment_service] = build_payment_service

app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(support_router)
app.include_router(wallet_router)
app.include_router(payments_router)
app.include_router(catalog_router)
app.include_router(fees_router)
app.include_router(config_router)
app.include_router(reconciliation_router)
app.include_router(reporting_router)


@app.get("/")
def home() -> dict[str, str]:
    return {"message": "Welcome to PayLink"}


@app.get("/health", tags=["Health"])
def health(db=Depends(get_db)) -> dict[str, str]:  # noqa: B008
    """Check whether the application can access its database."""
    try:
        db.execute(text("SELECT 1"))
        return {
            "status": "ok",
            "database": "connected",
        }
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail="Database unavailable",
        ) from exc