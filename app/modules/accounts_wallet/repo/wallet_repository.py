
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.modules.accounts_wallet.domain.models import Wallet, WalletHold


class WalletRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_wallet(self, wallet_id: str) -> Wallet | None:
        return self.db.get(Wallet, wallet_id)

    def create_wallet(self, wallet_id: str) -> Wallet:
        wallet = Wallet(
            id=wallet_id,
            available_balance=Decimal("0.00"),
            held_balance=Decimal("0.00"),
        )
        self.db.add(wallet)
        self.db.flush()
        return wallet

    def get_hold(self, payment_ref: str) -> WalletHold | None:
        return (
            self.db.query(WalletHold)
            .filter(WalletHold.payment_ref == payment_ref)
            .one_or_none()
        )

    def reserve_funds(self, wallet_id: str, amount: Decimal) -> bool:
        result = self.db.execute(
            update(Wallet)
            .where(
                Wallet.id == wallet_id,
                Wallet.available_balance >= amount,
            )
            .values(
                available_balance=Wallet.available_balance - amount,
                held_balance=Wallet.held_balance + amount,
            )
        )
        return result.rowcount == 1

    def create_hold(
        self,
        wallet_id: str,
        payment_ref: str,
        amount: Decimal,
    ) -> WalletHold:
        hold = WalletHold(
            id=str(uuid4()),
            wallet_id=wallet_id,
            payment_ref=payment_ref,
            amount=amount,
            status="ACTIVE",
        )
        self.db.add(hold)
        self.db.flush()
        return hold

    def finalize_hold(
        self,
        payment_ref: str,
        expected_status: str,
        new_status: str,
        reason: str | None = None,
    ) -> bool:
        result = self.db.execute(
            update(WalletHold)
            .where(
                WalletHold.payment_ref == payment_ref,
                WalletHold.status == expected_status,
            )
            .values(status=new_status, reason=reason)
        )
        return result.rowcount == 1

    def settle_held_funds(
        self,
        wallet_id: str,
        amount: Decimal,
        release: bool,
    ) -> bool:
        values = {
            "held_balance": Wallet.held_balance - amount,
        }

        if release:
            values["available_balance"] = Wallet.available_balance + amount

        result = self.db.execute(
            update(Wallet)
            .where(
                Wallet.id == wallet_id,
                Wallet.held_balance >= amount,
            )
            .values(**values)
        )
        return result.rowcount == 1

    def flush(self) -> None:
        self.db.flush()
