from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database import Base


def utc_now() -> datetime:
    return datetime.now(UTC)


class Wallet(Base):
    __tablename__ = "wallets"

    __table_args__ = (
        CheckConstraint(
            "available_balance >= 0",
            name="ck_wallet_available_nonnegative",
        ),
        CheckConstraint(
            "held_balance >= 0",
            name="ck_wallet_held_nonnegative",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)

    available_balance: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=Decimal("0.00"),
    )

    held_balance: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=Decimal("0.00"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )


class WalletHold(Base):
    __tablename__ = "wallet_holds"

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_wallet_hold_amount_positive"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)

    wallet_id: Mapped[str] = mapped_column(
        ForeignKey("wallets.id"),
        nullable=False,
        index=True,
    )

    payment_ref: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
    )

    amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="ACTIVE",
    )

    reason: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )
