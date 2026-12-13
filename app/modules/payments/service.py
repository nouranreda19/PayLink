import hashlib
import json
import uuid
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.modules.payments.models import Payment, PaymentStateHistory
from app.modules.payments.schemas import (
    InquiryRequest,
    InquiryResponse,
    PayBillRequest,
    PaymentResponse,
    StateHistoryItem,
    SupportPaymentDetailResponse,
)
from app.modules.payments.state_machine import PaymentLifecycle
from app.shared.clock import Clock
from app.shared.config_service import ConfigService
from app.shared.ports.audit_service import AuditActor, AuditEntityRef, AuditService
from app.shared.ports.biller_port import BillerPayStatus, BillerPort
from app.shared.ports.catalog_port import CatalogPort
from app.shared.ports.fee_port import FeePort
from app.shared.ports.fraud_port import FraudPort
from app.shared.ports.wallet_port import WalletNotFoundError, WalletPort


class AmountMismatchError(Exception):
    pass


class IdempotencyConflictError(Exception):
    pass


class PaymentNotFoundError(Exception):
    pass


class PaymentService:
    IDEMPOTENCY_TTL = timedelta(hours=24)
    CALLBACK_TIMEOUT = timedelta(minutes=15)

    def __init__(
        self,
        db: Session,
        clock: Clock,
        wallet_port: WalletPort,
        biller_port: BillerPort,
        catalog_port: CatalogPort,
        fee_port: FeePort,
        fraud_port: FraudPort,
        audit_service: AuditService | None = None,
        config_service: ConfigService | None = None,
    ) -> None:
        self.db = db
        self.clock = clock
        self.wallet_port = wallet_port
        self.biller_port = biller_port
        self.catalog_port = catalog_port
        self.fee_port = fee_port
        self.fraud_port = fraud_port
        self.audit_service = audit_service
        self.config_service = config_service

    def _resolve_wallet_id(self, user_id: str) -> UUID:
        row = self.db.execute(
            text("SELECT id FROM wallets WHERE user_id = :uid"),
            {"uid": user_id},
        ).first()

        if row is None:
            raise WalletNotFoundError(f"Wallet for user '{user_id}' not found.")

        return UUID(str(row[0]))

    def inquire_bill(self, req: InquiryRequest) -> InquiryResponse:
        info = self.catalog_port.validate_and_get_service(
            biller_id=UUID(req.biller_id),
            service_id=UUID(req.service_id),
            input_fields=req.input_fields,
        )

        inquiry_result = self.biller_port.inquire(
            biller_code=info.biller_code,
            service_code=info.service_code,
            input_fields=req.input_fields,
        )

        service_fee = self.fee_port.calculate_fee(
            biller_id=UUID(req.biller_id),
            service_id=UUID(req.service_id),
            bill_amount=inquiry_result.bill_amount,
        )

        total_amount = inquiry_result.bill_amount + service_fee

        return InquiryResponse(
            biller_id=req.biller_id,
            service_id=req.service_id,
            customer_inputs=req.input_fields,
            bill_amount=inquiry_result.bill_amount,
            service_fee=service_fee,
            total_amount=total_amount,
        )

    def _hash_request(self, req: PayBillRequest) -> str:
        canonical = json.dumps(req.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _persist_transitions(
        self,
        payment: Payment,
        lifecycle: PaymentLifecycle,
        triggered_by: str,
    ) -> None:
        for record in lifecycle.history:
            self.db.add(
                PaymentStateHistory(
                    id=str(uuid.uuid4()),
                    payment_id=payment.id,
                    from_state=record.from_state.value,
                    to_state=record.to_state.value,
                    reason=record.reason,
                    triggered_by=triggered_by,
                    changed_at=record.timestamp,
                )
            )

        payment.state = lifecycle.status.value
        payment.updated_at = self.clock.now()
        lifecycle.history.clear()

    @staticmethod
    def _get_payment_actor(payment: Payment) -> AuditActor:
        """Return the customer or agent who initiated the payment."""
        if payment.agent_id:
            return AuditActor(
                actor_id=payment.agent_id,
                actor_role="AGENT",
            )

        return AuditActor(
            actor_id=payment.customer_id,
            actor_role="CUSTOMER",
        )

    def _audit(
        self,
        payment: Payment,
        action: str,
        amount: Decimal | None,
        reason: str,
    ) -> None:
        if self.audit_service is None:
            return

        self.audit_service.record(
            actor=self._get_payment_actor(payment),
            action=action,
            entity_ref=AuditEntityRef(
                entity_type="PAYMENT",
                entity_id=UUID(payment.id),
            ),
            amount=amount,
            reason=reason,
            metadata={
                "reference": payment.reference,
                "state": payment.state,
                "executed_by": "SYSTEM",
            },
        )

    def get_callback_timeout(self) -> timedelta:
        if self.config_service is not None:
            try:
                cfg = self.config_service.get_config()
                return timedelta(seconds=cfg.async_callback_timeout_seconds)
            except ValueError:
                pass

        return self.CALLBACK_TIMEOUT

    def _validate_single_payment_limits(
        self,
        total_amount: Decimal,
    ) -> None:
        if self.config_service is None:
            return

        try:
            cfg = self.config_service.get_config()
        except ValueError:
            return

        if (
            total_amount < cfg.min_single_payment
            or total_amount > cfg.max_single_payment
        ):
            raise AmountMismatchError(
                f"Payment total {total_amount} must be between "
                f"{cfg.min_single_payment} and {cfg.max_single_payment}."
            )

    def pay_bill(
        self,
        idempotency_key: str,
        req: PayBillRequest,
    ) -> PaymentResponse:
        now = self.clock.now()
        req_hash = self._hash_request(req)

        existing_payment = (
            self.db.query(Payment)
            .filter(Payment.idempotency_key == idempotency_key)
            .one_or_none()
        )

        if existing_payment is not None:
            if existing_payment.request_hash != req_hash:
                raise IdempotencyConflictError(
                    "Idempotency-Key was already used with a different request payload."
                )

            return self._to_payment_response(existing_payment)

        info = self.catalog_port.validate_and_get_service(
            biller_id=UUID(req.biller_id),
            service_id=UUID(req.service_id),
            input_fields=req.customer_inputs,
        )

        is_agent = req.agent_id is not None

        service_fee = self.fee_port.calculate_fee(
            biller_id=UUID(req.biller_id),
            service_id=UUID(req.service_id),
            bill_amount=req.bill_amount,
        )

        agent_commission = self.fee_port.calculate_commission(
            fee_amount=service_fee,
            is_agent=is_agent,
        )

        expected_total = req.bill_amount + service_fee

        if req.total_amount != expected_total:
            raise AmountMismatchError(
                f"Expected payment total {expected_total}, got {req.total_amount}."
            )

        self._validate_single_payment_limits(expected_total)

        customer_wallet_id = self._resolve_wallet_id(req.customer_id)

        if req.agent_id:
            self._resolve_wallet_id(req.agent_id)

        actor_role = "AGENT" if req.agent_id else "CUSTOMER"
        payment_ref = f"PAY-{uuid.uuid4().hex[:12].upper()}"
        lifecycle = PaymentLifecycle(
            payment_ref=payment_ref,
            clock=self.clock,
        )

        payment = Payment(
            id=str(uuid.uuid4()),
            reference=payment_ref,
            idempotency_key=idempotency_key,
            request_hash=req_hash,
            customer_id=req.customer_id,
            agent_id=req.agent_id,
            biller_id=req.biller_id,
            service_id=req.service_id,
            customer_inputs=req.customer_inputs,
            bill_amount=req.bill_amount,
            service_fee=service_fee,
            total_amount=expected_total,
            agent_commission=agent_commission,
            state=lifecycle.status.value,
            created_at=now,
            updated_at=now,
        )

        self.db.add(payment)
        self.db.flush()

        self.db.add(
            PaymentStateHistory(
                id=str(uuid.uuid4()),
                payment_id=payment.id,
                from_state=None,
                to_state=lifecycle.status.value,
                reason="Payment initiated",
                triggered_by=actor_role,
                changed_at=now,
            )
        )

        # 1. Fraud check (FR-19)
        fraud_result = self.fraud_port.check(
            customer_id=UUID(req.customer_id),
            total_amount=expected_total,
        )

        if not fraud_result.passed:
            payment.failure_reason = fraud_result.reason or "Rejected by fraud rules"

            lifecycle.reject(reason=payment.failure_reason)

            self._persist_transitions(
                payment,
                lifecycle,
                triggered_by="FRAUD_ENGINE",
            )

            self._audit(
                payment,
                "PAYMENT_REJECTED",
                expected_total,
                payment.failure_reason,
            )

            self.db.commit()
            return self._to_payment_response(payment)

        # 2. Hold wallet funds (Initiated -> FundsHeld)
        self.wallet_port.hold(
            wallet_id=customer_wallet_id,
            amount=expected_total,
            payment_ref=payment.reference,
            actor=self._get_payment_actor(payment),
        )

        lifecycle.hold_funds(reason="Wallet funds reserved")

        self._persist_transitions(
            payment,
            lifecycle,
            triggered_by="SYSTEM",
        )

        self.db.commit()

        # 3. Dispatch to biller (FundsHeld -> SentToBiller)
        lifecycle.send_to_biller(reason="Dispatching payment to biller gateway")

        self._persist_transitions(
            payment,
            lifecycle,
            triggered_by="SYSTEM",
        )

        self.db.commit()

        biller_res = self.biller_port.pay(
            biller_code=info.biller_code,
            service_code=info.service_code,
            payment_ref=payment.reference,
            amount=payment.bill_amount,
            input_fields=payment.customer_inputs,
        )

        # 4. Handle outcome: CONFIRMED | ACCEPTED | REFUSED | TIMEOUT
        if biller_res.status == BillerPayStatus.CONFIRMED:
            self._complete_payment(
                payment,
                lifecycle,
                "Biller confirmed payment",
                "BILLER_SYNC",
            )

        elif biller_res.status == BillerPayStatus.ACCEPTED:
            # Async biller (TopUpNet) stays in SentToBiller awaiting callback
            payment.updated_at = self.clock.now()
            self.db.commit()

        elif biller_res.status == BillerPayStatus.REFUSED:
            self._fail_and_refund_payment(
                payment,
                lifecycle,
                biller_res.reason or "Biller refused payment",
                "BILLER_SYNC",
            )

        else:  # TIMEOUT
            payment.unknown_since = self.clock.now()

            lifecycle.timeout(reason=biller_res.reason or "Biller gateway timeout")

            self._persist_transitions(
                payment,
                lifecycle,
                triggered_by="SYSTEM",
            )

            self.db.commit()

        return self._to_payment_response(payment)

    def _complete_payment(
        self,
        payment: Payment,
        lifecycle: PaymentLifecycle,
        reason: str,
        triggered_by: str,
    ) -> None:
        customer_wallet_id = self._resolve_wallet_id(payment.customer_id)

        self.wallet_port.capture(
            wallet_id=customer_wallet_id,
            payment_ref=payment.reference,
            actor=self._get_payment_actor(payment),
        )

        if payment.agent_id and payment.agent_commission > Decimal("0.00"):
            agent_wallet_id = self._resolve_wallet_id(payment.agent_id)

            self.wallet_port.credit(
                wallet_id=agent_wallet_id,
                amount=payment.agent_commission,
                reason=f"Agent commission for {payment.reference}",
                payment_ref=payment.reference,
                entry_type="COMMISSION_CREDIT",
                actor=self._get_payment_actor(payment),
            )

        lifecycle.confirm(reason=reason)

        self._persist_transitions(
            payment,
            lifecycle,
            triggered_by=triggered_by,
        )

        self._audit(
            payment,
            "PAYMENT_COMPLETED",
            payment.total_amount,
            reason,
        )

        self.db.commit()

    def _fail_and_refund_payment(
        self,
        payment: Payment,
        lifecycle: PaymentLifecycle,
        reason: str,
        triggered_by: str,
    ) -> None:
        customer_wallet_id = self._resolve_wallet_id(payment.customer_id)
        payment.failure_reason = reason

        lifecycle.refuse(reason=reason)

        self.wallet_port.release(
            wallet_id=customer_wallet_id,
            payment_ref=payment.reference,
            reason=reason,
            actor=self._get_payment_actor(payment),
        )

        lifecycle.release_hold(
            reason="Auto-refunded held wallet funds after biller failure"
        )

        self._persist_transitions(
            payment,
            lifecycle,
            triggered_by=triggered_by,
        )

        self._audit(
            payment,
            "PAYMENT_REFUNDED",
            payment.total_amount,
            reason,
        )

        self.db.commit()

    def get_payment_detail(
        self,
        reference: str,
    ) -> SupportPaymentDetailResponse:
        payment = (
            self.db.query(Payment).filter(Payment.reference == reference).one_or_none()
        )

        if payment is None:
            raise PaymentNotFoundError(f"Payment '{reference}' not found.")

        return SupportPaymentDetailResponse(
            reference=payment.reference,
            state=payment.state,
            bill_amount=payment.bill_amount,
            service_fee=payment.service_fee,
            total_amount=payment.total_amount,
            agent_commission=payment.agent_commission,
            failure_reason=payment.failure_reason,
            created_at=payment.created_at,
            customer_id=payment.customer_id,
            agent_id=payment.agent_id,
            biller_id=payment.biller_id,
            service_id=payment.service_id,
            retry_count=payment.retry_count,
            state_history=[
                StateHistoryItem(
                    from_state=h.from_state,
                    to_state=h.to_state,
                    reason=h.reason,
                    triggered_by=h.triggered_by,
                    changed_at=h.changed_at,
                )
                for h in payment.state_history
            ],
        )

    def _to_payment_response(
        self,
        payment: Payment,
    ) -> PaymentResponse:
        return PaymentResponse(
            reference=payment.reference,
            state=payment.state,
            bill_amount=payment.bill_amount,
            service_fee=payment.service_fee,
            total_amount=payment.total_amount,
            agent_commission=payment.agent_commission,
            failure_reason=payment.failure_reason,
            created_at=payment.created_at,
        )
