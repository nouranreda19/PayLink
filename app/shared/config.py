import uuid

from sqlalchemy import Column, DateTime, Integer, Numeric, String

from app.shared.database import Base


class SystemConfig(Base):
    __tablename__ = "system_config"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))

    min_single_payment = Column(Numeric(19, 2), nullable=False)
    max_single_payment = Column(Numeric(19, 2), nullable=False)

    basic_daily_limit = Column(Numeric(19, 2), nullable=False)
    verified_daily_limit = Column(Numeric(19, 2), nullable=False)

    velocity_max_payments = Column(Integer, nullable=False)
    velocity_window_seconds = Column(Integer, nullable=False)
    velocity_block_minutes = Column(Integer, nullable=False)

    live_biller_timeout_seconds = Column(Integer, nullable=False)
    async_callback_timeout_seconds = Column(Integer, nullable=False)

    idempotency_retention_hours = Column(Integer, nullable=False)

    updated_at = Column(DateTime(timezone=True), nullable=False)