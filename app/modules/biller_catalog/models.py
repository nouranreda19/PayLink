import uuid

from sqlalchemy import JSON, Boolean, Column, Date, ForeignKey, Numeric, String
from sqlalchemy.orm import relationship

from app.shared.database import Base


class Biller(Base):
    __tablename__ = "billers"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))

    code = Column(String(50), unique=True, nullable=False)
    name = Column(String(100), nullable=False)
    protocol = Column(String(50), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    fee_type = Column(String(50), nullable=False)
    fixed_fee = Column(Numeric(19, 2))
    percentage_rate = Column(Numeric(7, 4))
    min_fee = Column(Numeric(19, 2))
    commission_rate = Column(Numeric(7, 4), nullable=False)

    services = relationship("BillerService", back_populates="biller")


class BillerService(Base):
    __tablename__ = "biller_services"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))

    biller_id = Column(String(36), ForeignKey("billers.id"), nullable=False)

    code = Column(String(50), nullable=False)
    name = Column(String(100), nullable=False)
    required_fields_schema = Column(JSON, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    biller = relationship("Biller", back_populates="services")

class FeeTier(Base):
    __tablename__ = "fee_tiers"

    id = Column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4())
    )

    biller_id = Column(
        String(36),
        ForeignKey("billers.id"),
        nullable=False
    )

    min_amount = Column(Numeric(19, 2), nullable=False)
    max_amount = Column(Numeric(19, 2), nullable=True)
    fee_amount = Column(Numeric(19, 2), nullable=False)


class Promotion(Base):
    __tablename__ = "promotions"

    id = Column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4())
    )

    biller_id = Column(
        String(36),
        ForeignKey("billers.id"),
        nullable=False
    )

    name = Column(String(100), nullable=False)

    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)

    is_active = Column(Boolean, default=True, nullable=False)