
import uuid

from sqlalchemy import Column, DateTime, ForeignKey, Numeric, String
from sqlalchemy.orm import relationship

from app.shared.database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )

    full_name = Column(String(150), nullable=False)
    phone_number = Column(String(20), unique=True, nullable=False)
    email = Column(String(254), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(30), nullable=False)
    verification_level = Column(
        String(20), default="basic", nullable=False
    )
    status = Column(String(20), nullable=False)
    blocked_until = Column(DateTime(timezone=True), nullable=True)
    block_reason = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False)

    wallet = relationship(
        "Wallet",
        back_populates="user",
        uselist=False,
    )


class Wallet(Base):
    __tablename__ = "wallets"

    id = Column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )

    user_id = Column(
        String(36),
        ForeignKey("users.id"),
        unique=True,
        nullable=False,
    )

    currency = Column(String(3), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False)

    user = relationship("User", back_populates="wallet")

    ledger_entries = relationship(
        "LedgerEntry",
        back_populates="wallet",
    )


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"

    id = Column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )

    wallet_id = Column(
        String(36),
        ForeignKey("wallets.id"),
        nullable=False,
        index=True,
    )

    payment_id = Column(
        String(36),
        ForeignKey("payments.id"),
        nullable=True,
    )

    refund_request_id = Column(String(36), nullable=True)

    entry_type = Column(String(30), nullable=False)
    available_delta = Column(Numeric(19, 2), nullable=False)
    held_delta = Column(Numeric(19, 2), nullable=False)
    reason = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False)

    wallet = relationship("Wallet", back_populates="ledger_entries")
