from collections.abc import Mapping
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Column, String, Table

from app.modules.biller_catalog import models as _catalog_models  # noqa: F401
from app.shared.database import Base
from app.shared.ports.audit_service import AuditActor, AuditEntityRef, AuditService
from app.shared.ports.biller_port import (
    BillerInquiryResult,
    BillerPayResult,
    BillerPayStatus,
    BillerPort,
)
from app.shared.ports.catalog_port import (
    BillerServiceInfo,
    CatalogPort,
    CatalogValidationError,
)
from app.shared.ports.fee_port import FeePort
from app.shared.ports.fraud_port import FraudCheckResult, FraudPort
from app.shared.ports.wallet_port import (
    HoldAlreadyFinalizedError,
    HoldNotFoundError,
    InsufficientFundsError,
    WalletBalances,
    WalletNotFoundError,
    WalletPort,
)

for _tbl_name, _cols in [
    ("users", [Column("id", String(36), primary_key=True)]),
    (
        "wallets",
        [
            Column("id", String(36), primary_key=True),
            Column("user_id", String(36), unique=True),
        ],
    ),
]:
    if _tbl_name not in Base.metadata.tables:
        Table(_tbl_name, Base.metadata, *_cols)


class FakeAuditService(AuditService):
    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def record(
        self,
        actor: AuditActor,
        action: str,
        entity_ref: AuditEntityRef,
        amount: Decimal | None,
        reason: str,
        metadata: Mapping[str, object] | None = None,
    ) -> None:
        self.records.append(
            {
                "actor": actor,
                "action": action,
                "entity_ref": entity_ref,
                "amount": amount,
                "reason": reason,
                "metadata": dict(metadata) if metadata else None,
            }
        )


class FakeWalletPort(WalletPort):
    def __init__(self) -> None:
        self.balances: dict[UUID, Decimal] = {}
        self.held: dict[UUID, Decimal] = {}
        self._holds: dict[str, tuple[UUID, Decimal, str]] = {}
        self.credit_calls: list[dict[str, Any]] = []
        self.actor_calls: list[dict[str, Any]] = []

    def hold(
        self,
        wallet_id: UUID,
        amount: Decimal,
        payment_ref: str,
        *,
        actor: AuditActor,
    ) -> None:
        self.actor_calls.append(
            {
                "operation": "hold",
                "wallet_id": wallet_id,
                "payment_ref": payment_ref,
                "actor": actor,
            }
        )

        if wallet_id not in self.balances:
            raise WalletNotFoundError(f"Wallet {wallet_id} not found")

        if self.balances[wallet_id] < amount:
            raise InsufficientFundsError("Insufficient wallet balance")

        self.balances[wallet_id] -= amount
        self.held[wallet_id] = self.held.get(wallet_id, Decimal("0.00")) + amount
        self._holds[payment_ref] = (wallet_id, amount, "ACTIVE")

    def capture(
        self,
        wallet_id: UUID,
        payment_ref: str,
        *,
        actor: AuditActor,
    ) -> None:
        self.actor_calls.append(
            {
                "operation": "capture",
                "wallet_id": wallet_id,
                "payment_ref": payment_ref,
                "actor": actor,
            }
        )

        if payment_ref not in self._holds:
            raise HoldNotFoundError(f"Hold {payment_ref} not found")

        w_id, amount, status = self._holds[payment_ref]

        if status != "ACTIVE":
            raise HoldAlreadyFinalizedError(f"Hold {payment_ref} already finalized")

        self.held[w_id] -= amount
        self._holds[payment_ref] = (w_id, amount, "CAPTURED")

    def release(
        self,
        wallet_id: UUID,
        payment_ref: str,
        reason: str,
        *,
        actor: AuditActor,
    ) -> None:
        self.actor_calls.append(
            {
                "operation": "release",
                "wallet_id": wallet_id,
                "payment_ref": payment_ref,
                "actor": actor,
            }
        )

        if payment_ref not in self._holds:
            raise HoldNotFoundError(f"Hold {payment_ref} not found")

        w_id, amount, status = self._holds[payment_ref]

        if status != "ACTIVE":
            raise HoldAlreadyFinalizedError(f"Hold {payment_ref} already finalized")

        self.held[w_id] -= amount
        self.balances[w_id] += amount
        self._holds[payment_ref] = (w_id, amount, "RELEASED")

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
        self.actor_calls.append(
            {
                "operation": "credit",
                "wallet_id": wallet_id,
                "payment_ref": payment_ref,
                "actor": actor,
            }
        )

        self.credit_calls.append(
            {
                "wallet_id": wallet_id,
                "amount": amount,
                "reason": reason,
                "payment_ref": payment_ref,
                "entry_type": entry_type,
            }
        )

        if wallet_id not in self.balances:
            self.balances[wallet_id] = Decimal("0.00")

        self.balances[wallet_id] += amount

    def get_balances(self, wallet_id: UUID) -> WalletBalances:
        return WalletBalances(
            available=self.balances.get(wallet_id, Decimal("0.00")),
            held=self.held.get(wallet_id, Decimal("0.00")),
        )


class FakeBillerPort(BillerPort):
    def __init__(self) -> None:
        self.next_inquiry_amount = Decimal("100.00")
        self.next_pay_status = BillerPayStatus.CONFIRMED
        self.next_biller_ref = "BILLER-REF-001"
        self.next_reason: str | None = None
        self.next_query_status = BillerPayStatus.CONFIRMED
        self.pay_calls: list[dict[str, Any]] = []
        self.query_calls: list[dict[str, Any]] = []

    def inquire(
        self,
        biller_code: str,
        service_code: str,
        input_fields: dict[str, Any],
    ) -> BillerInquiryResult:
        return BillerInquiryResult(
            bill_amount=self.next_inquiry_amount,
            raw_response={"due": str(self.next_inquiry_amount)},
        )

    def pay(
        self,
        biller_code: str,
        service_code: str,
        payment_ref: str,
        amount: Decimal,
        input_fields: dict[str, Any],
    ) -> BillerPayResult:
        self.pay_calls.append(
            {
                "biller_code": biller_code,
                "service_code": service_code,
                "payment_ref": payment_ref,
                "amount": amount,
                "input_fields": input_fields,
            }
        )
        return BillerPayResult(
            status=self.next_pay_status,
            biller_ref=self.next_biller_ref
            if self.next_pay_status
            in (
                BillerPayStatus.CONFIRMED,
                BillerPayStatus.ACCEPTED,
            )
            else None,
            reason=self.next_reason,
            raw_response={"status": self.next_pay_status.value},
        )

    def query_status(self, biller_code: str, payment_ref: str) -> BillerPayResult:
        self.query_calls.append(
            {"biller_code": biller_code, "payment_ref": payment_ref}
        )
        return BillerPayResult(
            status=self.next_query_status,
            biller_ref=self.next_biller_ref
            if self.next_query_status == BillerPayStatus.CONFIRMED
            else None,
            reason=self.next_reason,
            raw_response={"status": self.next_query_status.value},
        )


class FakeCatalogPort(CatalogPort):
    def __init__(self) -> None:
        self.is_active = True
        self.biller_code = "ELECTRO_CO"
        self.service_code = "POSTPAID"

    def validate_and_get_service(
        self,
        biller_id: UUID,
        service_id: UUID,
        input_fields: dict[str, Any],
    ) -> BillerServiceInfo:
        if not self.is_active:
            raise CatalogValidationError("Biller or service is disabled.")
        return BillerServiceInfo(
            biller_id=biller_id,
            biller_code=self.biller_code,
            service_id=service_id,
            service_code=self.service_code,
            is_active=True,
        )


class FakeFeePort(FeePort):
    def __init__(self) -> None:
        self.fixed_fee = Decimal("5.00")
        self.commission_rate = Decimal("0.20")

    def calculate_fee(
        self,
        biller_id: UUID,
        service_id: UUID,
        bill_amount: Decimal,
    ) -> Decimal:
        return self.fixed_fee

    def calculate_commission(
        self,
        fee_amount: Decimal,
        is_agent: bool,
    ) -> Decimal:
        if not is_agent:
            return Decimal("0.00")
        return (fee_amount * self.commission_rate).quantize(Decimal("0.01"))


class FakeFraudPort(FraudPort):
    def __init__(self) -> None:
        self.passed = True
        self.reason: str | None = None

    def check(
        self,
        customer_id: UUID,
        total_amount: Decimal,
    ) -> FraudCheckResult:
        return FraudCheckResult(
            passed=self.passed,
            reason=None
            if self.passed
            else (self.reason or "Fraud check blocked transaction"),
        )
