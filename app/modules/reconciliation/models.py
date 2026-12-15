import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.shared.database import Base


class SettlementFile(Base):
    __tablename__ = "settlement_files"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )

    biller_id: Mapped[str] = mapped_column(
        ForeignKey("billers.id"),
        nullable=False,
        index=True,
    )

    settlement_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    file_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    items: Mapped[list["ReconciliationItem"]] = relationship(
        back_populates="settlement_file",
    )


class ReconciliationItem(Base):
    __tablename__ = "reconciliation_items"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )

    settlement_file_id: Mapped[str] = mapped_column(
        ForeignKey("settlement_files.id"),
        nullable=False,
        index=True,
    )

    payment_id: Mapped[str | None] = mapped_column(
        ForeignKey("payments.id"),
        nullable=True,
        index=True,
    )

    payment_reference: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )

    file_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
    )

    file_status: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    paylink_state: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
    )

    resolution_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )

    notes: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    settlement_file: Mapped["SettlementFile"] = relationship(
        back_populates="items",
    )