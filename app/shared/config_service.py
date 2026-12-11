from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.shared.config import SystemConfig
from app.shared.ports.audit_service import (
    AuditActor,
    AuditEntityRef,
    AuditService,
)


class ConfigService:
    def __init__(
        self,
        db: Session,
        audit_service: AuditService | None = None,
    ):
        self.db = db
        self.audit_service = audit_service

    def get_config(self) -> SystemConfig:
        config = self.db.query(SystemConfig).one_or_none()

        if config is None:
            raise ValueError("System configuration not found")

        return config

    def initialize_config(
        self,
        idempotency_retention_hours: int,
    ) -> SystemConfig:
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

    def _save_update(
        self,
        config: SystemConfig,
        actor: AuditActor | None,
        action: str,
        before: dict[str, object],
        after: dict[str, object],
    ) -> SystemConfig:
        try:
            if actor is not None:
                if self.audit_service is None:
                    raise RuntimeError("Audit service is not configured")

                self.audit_service.record(
                    actor=actor,
                    action=action,
                    entity_ref=AuditEntityRef(
                        entity_type="SYSTEM_CONFIG",
                        entity_id=UUID(str(config.id)),
                    ),
                    amount=None,
                    reason="System configuration updated",
                    metadata={
                        "before": before,
                        "after": after,
                    },
                )

            self.db.commit()

        except Exception:
            self.db.rollback()
            raise

        self.db.refresh(config)

        return config

    def update_limits(
        self,
        min_single_payment: Decimal,
        max_single_payment: Decimal,
        basic_daily_limit: Decimal,
        verified_daily_limit: Decimal,
        actor: AuditActor | None = None,
    ) -> SystemConfig:
        if not (
            0 < min_single_payment <= max_single_payment
            and 0 < basic_daily_limit <= verified_daily_limit
        ):
            raise ValueError("Invalid payment limits")

        config = self.get_config()

        before = {
            "min_single_payment": str(config.min_single_payment),
            "max_single_payment": str(config.max_single_payment),
            "basic_daily_limit": str(config.basic_daily_limit),
            "verified_daily_limit": str(config.verified_daily_limit),
        }

        config.min_single_payment = min_single_payment
        config.max_single_payment = max_single_payment
        config.basic_daily_limit = basic_daily_limit
        config.verified_daily_limit = verified_daily_limit
        config.updated_at = datetime.now(UTC)

        after = {
            "min_single_payment": str(min_single_payment),
            "max_single_payment": str(max_single_payment),
            "basic_daily_limit": str(basic_daily_limit),
            "verified_daily_limit": str(verified_daily_limit),
        }

        return self._save_update(
            config=config,
            actor=actor,
            action="UPDATE_PAYMENT_LIMITS",
            before=before,
            after=after,
        )

    def update_velocity_settings(
        self,
        max_payments: int,
        window_seconds: int,
        block_minutes: int,
        actor: AuditActor | None = None,
    ) -> SystemConfig:
        if min(max_payments, window_seconds, block_minutes) <= 0:
            raise ValueError("Invalid velocity settings")

        config = self.get_config()

        before = {
            "velocity_max_payments": config.velocity_max_payments,
            "velocity_window_seconds": config.velocity_window_seconds,
            "velocity_block_minutes": config.velocity_block_minutes,
        }

        config.velocity_max_payments = max_payments
        config.velocity_window_seconds = window_seconds
        config.velocity_block_minutes = block_minutes
        config.updated_at = datetime.now(UTC)

        after = {
            "velocity_max_payments": max_payments,
            "velocity_window_seconds": window_seconds,
            "velocity_block_minutes": block_minutes,
        }

        return self._save_update(
            config=config,
            actor=actor,
            action="UPDATE_VELOCITY_SETTINGS",
            before=before,
            after=after,
        )