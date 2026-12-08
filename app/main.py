
from fastapi import Depends, FastAPI
from sqlalchemy.orm import Session

from app.integrations.billers.gateway import BillerGatewayAdapter
from app.modules.accounts_wallet.api.router import router as wallets_router
from app.modules.accounts_wallet.domain import models as wallet_models  # noqa: F401
from app.modules.accounts_wallet.service.wallet_service import WalletService
from collections.abc import Generator
from typing import Annotated

from fastapi import Depends, FastAPI
from sqlalchemy.orm import Session

from app.modules.payments.router import get_payment_service
from app.modules.payments.router import router as payments_router
from app.modules.payments.service import PaymentService
from app.shared.clock import SystemClock
from app.shared.database import Base, engine, get_db

Base.metadata.create_all(bind=engine)

app = FastAPI(title="PayLink API", version="1.0.0")


def build_payment_service(
    db: Session = Depends(get_db),  # noqa: B008
) -> PaymentService:
    return PaymentService(
        db=db,
        clock=SystemClock(),
        wallet_port=WalletService(db),
        biller_port=BillerGatewayAdapter(),
        catalog_port=None,  # type: ignore[arg-type]
        fee_port=None,  # type: ignore[arg-type]
        fraud_port=None,  # type: ignore[arg-type]
        audit_service=None,
    )


app.dependency_overrides[get_payment_service] = build_payment_service

app.include_router(payments_router)
app.include_router(wallets_router)


@app.get("/")
def home() -> dict[str, str]:
    return {"message": "Welcome to PayLink"}
