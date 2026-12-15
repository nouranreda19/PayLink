
from fastapi import Depends, FastAPI
from sqlalchemy.exc import SQLAlchemyError

from app.integrations.billers.gateway import BillerGatewayAdapter
from app.modules.accounts_wallet.api.router import auth_router
from app.modules.accounts_wallet.api.router import router as wallet_router
from app.modules.accounts_wallet.repo.wallet_adapter import WalletAdapter
from app.modules.audit.repo.audit_adapter import AuditAdapter
from app.modules.biller_catalog.router import router as catalog_router
from app.modules.biller_catalog.service import CatalogService
from app.modules.fees.router import router as fees_router
from app.modules.fees.service import FeeService
from app.modules.payments.event_publisher import RabbitMQEventPublisher
from app.modules.payments.fraud_adapter import ConfigFraudAdapter
from app.modules.payments.router import get_payment_service
from app.modules.payments.router import router as payments_router
from app.modules.payments.service import PaymentService
from app.modules.reconciliation.router import router as reconciliation_router
from app.modules.reporting.router import router as reporting_router
from app.shared.clock import SystemClock
from app.shared.config_router import router as config_router
from app.shared.config_service import ConfigService
from app.shared.database import get_db

app = FastAPI(title="PayLink API", version="1.0.0")


def build_payment_service(
    db=Depends(get_db),  # noqa: B008
) -> PaymentService:
    """Composition root for PaymentService with real module adapters."""

    clock = SystemClock()
    config_service = ConfigService(db)

    try:
        config_service.initialize_config(idempotency_retention_hours=24)
    except SQLAlchemyError:
        db.rollback()

    # Publish payment events through RabbitMQ.
    event_publisher = RabbitMQEventPublisher()

    return PaymentService(
        db=db,
        clock=clock,
        wallet_port=WalletAdapter(db=db, clock=clock),
        biller_port=BillerGatewayAdapter(),
        catalog_port=CatalogService(db),
        fee_port=FeeService(db),
        fraud_port=ConfigFraudAdapter(
            db=db,
            clock=clock,
            config_service=config_service,
        ),
        audit_service=AuditAdapter(db, clock),
        config_service=config_service,
        event_publisher=event_publisher,
    )


app.dependency_overrides[get_payment_service] = build_payment_service

app.include_router(auth_router)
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
