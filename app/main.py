from collections.abc import Generator

from fastapi import Depends, FastAPI
from sqlalchemy.orm import Session

from app.integrations.billers.gateway import BillerGatewayAdapter
from app.modules.payments.router import get_payment_service
from app.modules.payments.router import router as payments_router
from app.modules.payments.service import PaymentService
from app.shared.clock import SystemClock
from app.shared.database import Base, SessionLocal, engine

# Ensure payment tables exist when running locally
Base.metadata.create_all(bind=engine)

app = FastAPI(title="PayLink API", version="1.0.0")


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def build_payment_service(db: Session = Depends(get_db)) -> PaymentService:  # noqa: B008
    """
    Composition root for PaymentService.
    TODO(team-integration): Replace None placeholders with concrete adapters:
      - wallet_port: WalletAdapter(db)
      - biller_port: BillerGatewayAdapter()
      - catalog_port: CatalogAdapter(db)
      - fee_port: FeeAdapter(db)
      - fraud_port: FraudAdapter(db)
      - audit_service: AuditServiceAdapter(db)
    """
    return PaymentService(
        db=db,
        clock=SystemClock(),
        wallet_port=None,   # type: ignore[arg-type]
        biller_port=BillerGatewayAdapter(),
        catalog_port=None,  # type: ignore[arg-type]
        fee_port=None,      # type: ignore[arg-type]
        fraud_port=None,    # type: ignore[arg-type]
        audit_service=None,
    )


app.dependency_overrides[get_payment_service] = build_payment_service
app.include_router(payments_router)


@app.get("/")
def home() -> dict[str, str]:
    return {"message": "Welcome to PayLink"}
