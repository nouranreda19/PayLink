from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.shared.config import SystemConfig


class ConfigService:
    def __init__(self, db: Session):
        self.db = db

    def get_config(self) -> SystemConfig:
        config = self.db.query(SystemConfig).one_or_none()

        if config is None:
            raise ValueError("System configuration not found")

        return config

    def initialize_config(self, idempotency_retention_hours: int) -> SystemConfig:
        config = self.db.query(SystemConfig).one_or_none()

        if config is not None:
            return config

        if idempotency_retention_hours <= 0:
            raise ValueError("Retention hours must be positive")

        config = SystemConfig(
            min_single_payment=Decimal("5.00"),
            max_single_payment=Decimal("10000.00"),
            basic_daily_limit=Decimal("5000.00"),
            verified_daily_limit=Decimal("30000.00"),
            velocity_max_payments=5,
            velocity_window_seconds=60,
            velocity_block_minutes=10,
            live_biller_timeout_seconds=10,
            async_callback_timeout_seconds=300,
            idempotency_retention_hours=idempotency_retention_hours,
            updated_at=datetime.now(UTC),
        )

        self.db.add(config)
        self.db.commit()
        self.db.refresh(config)

        return config

    def update_limits(
        self,
        min_single_payment: Decimal,
        max_single_payment: Decimal,
        basic_daily_limit: Decimal,
        verified_daily_limit: Decimal,
    ) -> SystemConfig:
        if not (
            0 < min_single_payment <= max_single_payment
            and 0 < basic_daily_limit <= verified_daily_limit
        ):
            raise ValueError("Invalid payment limits")

        config = self.get_config()

        config.min_single_payment = min_single_payment
        config.max_single_payment = max_single_payment
        config.basic_daily_limit = basic_daily_limit
        config.verified_daily_limit = verified_daily_limit
        config.updated_at = datetime.now(UTC)

        self.db.commit()
        self.db.refresh(config)

        return config

    def update_velocity_settings(
        self,
        max_payments: int,
        window_seconds: int,
        block_minutes: int,
    ) -> SystemConfig:
        if min(max_payments, window_seconds, block_minutes) <= 0:
            raise ValueError("Invalid velocity settings")

        config = self.get_config()

        config.velocity_max_payments = max_payments
        config.velocity_window_seconds = window_seconds
        config.velocity_block_minutes = block_minutes
        config.updated_at = datetime.now(UTC)

        self.db.commit()
        self.db.refresh(config)

        return config
