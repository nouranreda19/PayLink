from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.accounts_wallet.models import LedgerEntry, Wallet
from app.modules.payments.models import Payment


class WalletRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_wallet_for_update(
        self,
        wallet_id: UUID,
    ) -> Wallet | None:
        query = self.db.query(Wallet).filter(
            Wallet.id == str(wallet_id)
        )

        if self.db.get_bind().dialect.name == "mssql":
            query = query.with_hint(
                Wallet,
                "WITH (UPDLOCK, ROWLOCK)",
                dialect_name="mssql",
            )

        return query.one_or_none()

    def get_wallet(self, wallet_id: UUID) -> Wallet | None:
        return (
            self.db.query(Wallet)
            .filter(Wallet.id == str(wallet_id))
            .one_or_none()
        )

    def get_payment_by_reference(
        self,
        payment_ref: str,
    ) -> Payment | None:
        return (
            self.db.query(Payment)
            .filter(Payment.reference == payment_ref)
            .one_or_none()
        )

    def get_ledger_entries(
        self,
        wallet_id: UUID,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[LedgerEntry]:
        query = (
            self.db.query(LedgerEntry)
            .filter(LedgerEntry.wallet_id == str(wallet_id))
            .order_by(
                LedgerEntry.created_at.desc(),
                LedgerEntry.id.desc(),
            )
        )

        if offset:
            query = query.offset(offset)

        if limit is not None:
            query = query.limit(limit)

        return query.all()

    def get_payment_entries(
        self,
        wallet_id: UUID,
        payment_id: str,
    ) -> list[LedgerEntry]:
        return (
            self.db.query(LedgerEntry)
            .filter(
                LedgerEntry.wallet_id == str(wallet_id),
                LedgerEntry.payment_id == payment_id,
            )
            .order_by(
                LedgerEntry.created_at,
                LedgerEntry.id,
            )
            .all()
        )

    def add_ledger_entry(
        self,
        wallet_id: UUID,
        entry_type: str,
        available_delta: Decimal,
        held_delta: Decimal,
        reason: str,
        created_at: datetime,
        payment_id: str | None = None,
    ) -> LedgerEntry:
        entry = LedgerEntry(
            wallet_id=str(wallet_id),
            payment_id=payment_id,
            entry_type=entry_type,
            available_delta=available_delta,
            held_delta=held_delta,
            reason=reason,
            created_at=created_at,
        )

        self.db.add(entry)
        self.db.flush()

        return entry