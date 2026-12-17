from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.integrations.billers.gateway import BillerGatewayAdapter
from app.modules.accounts_wallet.repo.wallet_adapter import WalletAdapter
from app.modules.audit.repo.audit_adapter import AuditAdapter
from app.modules.biller_catalog.service import CatalogService
from app.modules.fees.service import FeeService
from app.modules.payments.event_publisher import RabbitMQEventPublisher
from app.modules.payments.fraud_adapter import ConfigFraudAdapter
from app.modules.payments.service import PaymentService
from app.shared.clock import SystemClock
from app.shared.config_service import ConfigService


def create_payment_service(db: Session) -> PaymentService:
    """Build PaymentService with real module adapters."""

    clock = SystemClock()
    config_service = ConfigService(db)

    try:
        config_service.initialize_config(
            idempotency_retention_hours=24
        )
    except SQLAlchemyError:
        db.rollback()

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