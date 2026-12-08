
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.modules.accounts_wallet.domain.models import Wallet
from app.modules.accounts_wallet.repo.wallet_repository import WalletRepository
from app.shared.ports.wallet_port import (
    HoldAlreadyFinalizedError,
    HoldNotFoundError,
    InsufficientFundsError,
    WalletBalances,
    WalletError,
    WalletNotFoundError,
)


class WalletService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repository = WalletRepository(db)

    def create_wallet(self) -> Wallet:
        wallet_id = str(uuid4())
        return self.repository.create_wallet(wallet_id)

    def hold(
        self,
        wallet_id: UUID,
        amount: Decimal,
        payment_ref: str,
    ) -> None:
        if amount <= Decimal("0.00"):
            raise ValueError("Hold amount must be positive.")

        wallet = self.repository.get_wallet(str(wallet_id))
        if wallet is None:
            raise WalletNotFoundError(
                f"Wallet '{wallet_id}' does not exist."
            )

        if self.repository.get_hold(payment_ref) is not None:
            raise HoldAlreadyFinalizedError(
                f"A hold already exists for payment '{payment_ref}'."
            )

        if not self.repository.reserve_funds(str(wallet_id), amount):
            raise InsufficientFundsError(
                "Wallet has insufficient available funds."
            )

        self.repository.create_hold(str(wallet_id), payment_ref, amount)
        self.repository.flush()

    def capture(self, wallet_id: UUID, payment_ref: str) -> None:
        self._finalize(wallet_id, payment_ref, "CAPTURED")

    def release(
        self,
        wallet_id: UUID,
        payment_ref: str,
        reason: str,
    ) -> None:
        self._finalize(wallet_id, payment_ref, "RELEASED", reason)

    def _finalize(
        self,
        wallet_id: UUID,
        payment_ref: str,
        new_status: str,
        reason: str | None = None,
    ) -> None:
        hold = self.repository.get_hold(payment_ref)

        if hold is None or hold.wallet_id != str(wallet_id):
            raise HoldNotFoundError(
                f"No hold found for payment '{payment_ref}'."
            )

        if hold.status != "ACTIVE":
            raise HoldAlreadyFinalizedError(
                f"Hold for payment '{payment_ref}' is already finalized."
            )

        finalized = self.repository.finalize_hold(
            payment_ref=payment_ref,
            expected_status="ACTIVE",
            new_status=new_status,
            reason=reason,
        )

        if not finalized:
            raise HoldAlreadyFinalizedError(
                f"Hold for payment '{payment_ref}' was already finalized."
            )

        settled = self.repository.settle_held_funds(
            wallet_id=str(wallet_id),
            amount=hold.amount,
            release=new_status == "RELEASED",
        )

        if not settled:
            raise WalletError(
                f"Could not settle held funds for payment '{payment_ref}'."
            )

        self.repository.flush()

    def credit(
        self,
        wallet_id: UUID,
        amount: Decimal,
        reason: str,
    ) -> None:
        if amount <= Decimal("0.00"):
            raise ValueError("Credit amount must be positive.")

        wallet = self.repository.get_wallet(str(wallet_id))
        if wallet is None:
            raise WalletNotFoundError(
                f"Wallet '{wallet_id}' does not exist."
            )

        wallet.available_balance += amount
        self.repository.flush()

    def get_balances(self, wallet_id: UUID) -> WalletBalances:
        wallet = self.repository.get_wallet(str(wallet_id))

        if wallet is None:
            raise WalletNotFoundError(
                f"Wallet '{wallet_id}' does not exist."
            )

        return WalletBalances(
            available=wallet.available_balance,
            held=wallet.held_balance,
        )
