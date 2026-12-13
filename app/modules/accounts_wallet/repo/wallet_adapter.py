from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.accounts_wallet.domain.ledger import (
    LedgerEntry as DomainLedgerEntry,
)
from app.modules.accounts_wallet.domain.ledger import calculate_balances
from app.modules.accounts_wallet.repo.wallet_repository import WalletRepository
from app.modules.audit.repo.audit_adapter import AuditAdapter
from app.shared.clock import Clock
from app.shared.ports.audit_service import (
    AuditActor,
    AuditEntityRef,
    AuditService,
)
from app.shared.ports.wallet_port import (
    HoldAlreadyFinalizedError,
    HoldNotFoundError,
    InsufficientFundsError,
    WalletBalances,
    WalletError,
    WalletNotFoundError,
)


class WalletAdapter:
    def __init__(
        self,
        db: Session,
        clock: Clock,
        audit_service: AuditService | None = None,
    ) -> None:
        self.repository = WalletRepository(db)
        self.clock = clock
        self.audit_service = audit_service or AuditAdapter(db, clock)

    def hold(
        self,
        wallet_id: UUID,
        amount: Decimal,
        payment_ref: str,
        *,
        actor: AuditActor,
    ) -> None:
        self._validate_amount(amount)

        wallet = self.repository.get_wallet_for_update(wallet_id)

        if wallet is None:
            raise WalletNotFoundError("Wallet not found.")

        payment = self.repository.get_payment_by_reference(payment_ref)

        if payment is None:
            raise WalletError("Payment not found.")

        existing_entries = self.repository.get_payment_entries(
            wallet_id,
            payment.id,
        )

        if existing_entries:
            raise HoldAlreadyFinalizedError("A hold already exists for this payment.")

        balances = self._calculate_wallet_balances(wallet_id)

        if balances.available < amount:
            raise InsufficientFundsError("Insufficient wallet balance.")

        entry = self.repository.add_ledger_entry(
            wallet_id=wallet_id,
            entry_type="HOLD",
            available_delta=-amount,
            held_delta=amount,
            reason="Payment hold",
            created_at=self.clock.now(),
            payment_id=payment.id,
        )

        self._record_ledger_audit(
            entry=entry,
            action="LEDGER_HOLD",
            amount=amount,
            reason=entry.reason,
            actor=actor,
        )

    def capture(
        self,
        wallet_id: UUID,
        payment_ref: str,
        *,
        actor: AuditActor,
    ) -> None:
        wallet = self.repository.get_wallet_for_update(wallet_id)

        if wallet is None:
            raise WalletNotFoundError("Wallet not found.")

        payment = self.repository.get_payment_by_reference(payment_ref)

        if payment is None:
            raise HoldNotFoundError("Payment hold not found.")

        entries = self.repository.get_payment_entries(
            wallet_id,
            payment.id,
        )

        held_amount = self._get_active_hold_amount(entries)

        if not entries:
            raise HoldNotFoundError("Payment hold not found.")

        if held_amount <= Decimal("0.00"):
            raise HoldAlreadyFinalizedError("Payment hold is already finalized.")

        entry = self.repository.add_ledger_entry(
            wallet_id=wallet_id,
            entry_type="CAPTURE",
            available_delta=Decimal("0.00"),
            held_delta=-held_amount,
            reason="Payment captured",
            created_at=self.clock.now(),
            payment_id=payment.id,
        )

        self._record_ledger_audit(
            entry=entry,
            action="LEDGER_CAPTURE",
            amount=held_amount,
            reason=entry.reason,
            actor=actor,
        )

    def release(
        self,
        wallet_id: UUID,
        payment_ref: str,
        reason: str,
        *,
        actor: AuditActor,
    ) -> None:
        wallet = self.repository.get_wallet_for_update(wallet_id)

        if wallet is None:
            raise WalletNotFoundError("Wallet not found.")

        payment = self.repository.get_payment_by_reference(payment_ref)

        if payment is None:
            raise HoldNotFoundError("Payment hold not found.")

        entries = self.repository.get_payment_entries(
            wallet_id,
            payment.id,
        )

        held_amount = self._get_active_hold_amount(entries)

        if not entries:
            raise HoldNotFoundError("Payment hold not found.")

        if held_amount <= Decimal("0.00"):
            raise HoldAlreadyFinalizedError("Payment hold is already finalized.")

        entry = self.repository.add_ledger_entry(
            wallet_id=wallet_id,
            entry_type="RELEASE",
            available_delta=held_amount,
            held_delta=-held_amount,
            reason=reason,
            created_at=self.clock.now(),
            payment_id=payment.id,
        )

        self._record_ledger_audit(
            entry=entry,
            action="LEDGER_RELEASE",
            amount=held_amount,
            reason=reason,
            actor=actor,
        )

    def credit(
        self,
        wallet_id: UUID,
        amount: Decimal,
        reason: str,
        payment_ref: str | None = None,
        *,
        entry_type: str,
        actor: AuditActor,
    ) -> None:
        self._validate_amount(amount)

        wallet = self.repository.get_wallet_for_update(wallet_id)

        if wallet is None:
            raise WalletNotFoundError("Wallet not found.")

        payment_id = None

        if payment_ref is not None:
            payment = self.repository.get_payment_by_reference(payment_ref)

            if payment is None:
                raise WalletError("Payment not found.")

            payment_id = payment.id

        entry = self.repository.add_ledger_entry(
            wallet_id=wallet_id,
            entry_type=entry_type,
            available_delta=amount,
            held_delta=Decimal("0.00"),
            reason=reason,
            created_at=self.clock.now(),
            payment_id=payment_id,
        )

        self._record_ledger_audit(
            entry=entry,
            action=f"LEDGER_{entry_type}",
            amount=amount,
            reason=reason,
            actor=actor,
        )

    def get_balances(self, wallet_id: UUID) -> WalletBalances:
        wallet = self.repository.get_wallet_for_update(wallet_id)

        if wallet is None:
            raise WalletNotFoundError("Wallet not found.")

        return self._calculate_wallet_balances(wallet_id)

    def get_transaction_history(
        self,
        wallet_id: UUID,
        limit: int = 50,
        offset: int = 0,
    ) -> list:
        wallet = self.repository.get_wallet(wallet_id)

        if wallet is None:
            raise WalletNotFoundError("Wallet not found.")

        return self.repository.get_ledger_entries(
            wallet_id,
            limit=limit,
            offset=offset,
        )

    def _record_ledger_audit(
        self,
        entry,
        action: str,
        amount: Decimal,
        reason: str,
        actor: AuditActor,
    ) -> None:
        self.audit_service.record(
            actor=actor,
            action=action,
            entity_ref=AuditEntityRef(
                entity_type="LEDGER_ENTRY",
                entity_id=UUID(entry.id),
            ),
            amount=amount,
            reason=reason,
            metadata={
                "wallet_id": entry.wallet_id,
                "ledger_entry_type": entry.entry_type,
                "payment_id": entry.payment_id,
                "executed_by": "SYSTEM",
            },
        )

    def _calculate_wallet_balances(
        self,
        wallet_id: UUID,
    ) -> WalletBalances:
        entries = self.repository.get_ledger_entries(wallet_id)

        domain_entries = [
            DomainLedgerEntry(
                available_delta=entry.available_delta,
                held_delta=entry.held_delta,
            )
            for entry in entries
        ]

        return calculate_balances(domain_entries)

    @staticmethod
    def _get_active_hold_amount(entries: list) -> Decimal:
        return sum(
            (entry.held_delta for entry in entries),
            Decimal("0.00"),
        )

    @staticmethod
    def _validate_amount(amount: Decimal) -> None:
        if not amount.is_finite() or amount <= Decimal("0.00"):
            raise WalletError("Amount must be a positive finite Decimal.")
