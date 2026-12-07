import hashlib
import json
import uuid
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.payments.models import (
    BillInquiry,
    IdempotencyKey,
    Payment,
    PaymentStateHistory,
)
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
from app.shared.ports.audit_service import AuditActor, AuditEntityRef, AuditService
from app.shared.ports.biller_port import BillerPayStatus, BillerPort
from app.shared.ports.catalog_port import CatalogPort
from app.shared.ports.fee_port import FeePort
from app.shared.ports.fraud_port import FraudPort
from app.shared.ports.wallet_port import WalletPort


class InquiryNotFoundError(Exception):
    pass


class AmountMismatchError(Exception):
    pass


class IdempotencyConflictError(Exception):
    pass


class PaymentNotFoundError(Exception):
    pass


class PaymentService:
    IDEMPOTENCY_TTL = timedelta(hours=24)
    FIRST_RETRY_DELAY = timedelta(minutes=2)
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
    ) -> None:
        self.db = db
        self.clock = clock
        self.wallet_port = wallet_port
        self.biller_port = biller_port
        self.catalog_port = catalog_port
        self.fee_port = fee_port
        self.fraud_port = fraud_port
        self.audit_service = audit_service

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
        fee_amount = self.fee_port.calculate_fee(
            biller_id=UUID(req.biller_id),
            service_id=UUID(req.service_id),
            bill_amount=inquiry_result.bill_amount,
        )
        total_amount = inquiry_result.bill_amount + fee_amount

        inquiry = BillInquiry(
            id=str(uuid.uuid4()),
            customer_id=req.customer_id,
            biller_id=req.biller_id,
            service_id=req.service_id,
            input_fields=req.input_fields,
            bill_amount=inquiry_result.bill_amount,
            fee_amount=fee_amount,
            total_amount=total_amount,
            created_at=self.clock.now(),
        )
        self.db.add(inquiry)
        self.db.commit()

        return InquiryResponse(
            inquiry_id=inquiry.id,
            bill_amount=inquiry.bill_amount,
            fee_amount=inquiry.fee_amount,
            total_amount=inquiry.total_amount,
        )

    def _hash_request(self, req: PayBillRequest) -> str:
        canonical = json.dumps(req.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _persist_transitions(self, payment: Payment, lifecycle: PaymentLifecycle) -> None:
        for record in lifecycle.history:
            self.db.add(
                PaymentStateHistory(
                    id=str(uuid.uuid4()),
                    payment_id=payment.id,
                    from_state=record.from_state.value,
                    to_state=record.to_state.value,
                    reason=record.reason,
                    created_at=record.timestamp,
                )
            )
        payment.status = lifecycle.status.value
        payment.updated_at = self.clock.now()
        lifecycle.history.clear()

    def _audit(
        self,
        payment: Payment,
        action: str,
        amount: Decimal | None,
        reason: str,
    ) -> None:
        if self.audit_service is None:
            return
        actor_id = payment.agent_id or payment.customer_id
        actor_role = "AGENT" if payment.agent_id else "CUSTOMER"
        self.audit_service.record(
            actor=AuditActor(actor_id=actor_id, actor_role=actor_role),
            action=action,
            entity_ref=AuditEntityRef(entity_type="PAYMENT", entity_id=UUID(payment.id)),
            amount=amount,
            reason=reason,
            metadata={"reference": payment.reference, "status": payment.status},
        )

    def pay_bill(self, idempotency_key: str, req: PayBillRequest) -> PaymentResponse:
        now = self.clock.now()
        req_hash = self._hash_request(req)

        existing_idem = self.db.get(IdempotencyKey, idempotency_key)
        if existing_idem is not None:
            expires_at = existing_idem.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=now.tzinfo)
            if expires_at > now:
                if existing_idem.request_hash != req_hash:
                    raise IdempotencyConflictError(
                        "Idempotency-Key was already used with a different request payload."
                    )
                existing_payment = (
                    self.db.query(Payment)
                    .filter(Payment.reference == existing_idem.payment_reference)
                    .one()
                )
                return self._to_payment_response(existing_payment)
            else:
                self.db.delete(existing_idem)
                self.db.flush()

        inquiry = self.db.get(BillInquiry, req.inquiry_id)
        if inquiry is None:
            raise InquiryNotFoundError(f"Inquiry '{req.inquiry_id}' not found.")

        info = self.catalog_port.validate_and_get_service(
            biller_id=UUID(inquiry.biller_id),
            service_id=UUID(inquiry.service_id),
            input_fields=inquiry.input_fields,
        )

        is_agent = req.agent_id is not None
        fee_amount = self.fee_port.calculate_fee(
            biller_id=UUID(inquiry.biller_id),
            service_id=UUID(inquiry.service_id),
            bill_amount=inquiry.bill_amount,
        )
        commission_amount = self.fee_port.calculate_commission(
            fee_amount=fee_amount,
            is_agent=is_agent,
        )
        expected_total = inquiry.bill_amount + fee_amount
        if req.amount != expected_total:
            raise AmountMismatchError(
                f"Expected payment amount {expected_total}, got {req.amount}."
            )

        payment_ref = f"PAY-{uuid.uuid4().hex[:12].upper()}"
        lifecycle = PaymentLifecycle(payment_ref=payment_ref, clock=self.clock)

        payment = Payment(
            id=str(uuid.uuid4()),
            reference=payment_ref,
            inquiry_id=inquiry.id,
            customer_id=req.customer_id,
            wallet_id=req.wallet_id,
            agent_id=req.agent_id,
            agent_wallet_id=req.agent_wallet_id,
            biller_id=inquiry.biller_id,
            biller_code=info.biller_code,
            service_code=info.service_code,
            input_fields=inquiry.input_fields,
            bill_amount=inquiry.bill_amount,
            fee_amount=fee_amount,
            total_amount=expected_total,
            commission_amount=commission_amount,
            status=lifecycle.status.value,
            created_at=now,
            updated_at=now,
        )
        self.db.add(payment)
        self.db.flush()

        idem_record = IdempotencyKey(
            key=idempotency_key,
            request_hash=req_hash,
            payment_reference=payment.reference,
            created_at=now,
            expires_at=now + self.IDEMPOTENCY_TTL,
        )
        self.db.add(idem_record)

        # 1. Fraud check (FR-19)
        fraud_result = self.fraud_port.check(
            customer_id=UUID(req.customer_id),
            total_amount=expected_total,
        )
        if not fraud_result.passed:
            payment.failure_reason = fraud_result.reason or "Rejected by fraud rules"
            lifecycle.reject(reason=payment.failure_reason)
            self._persist_transitions(payment, lifecycle)
            self._audit(payment, "PAYMENT_REJECTED", expected_total, payment.failure_reason)
            self.db.commit()
            return self._to_payment_response(payment)

        # 2. Hold wallet funds (Initiated -> FundsHeld)
        self.wallet_port.hold(
            wallet_id=UUID(req.wallet_id),
            amount=expected_total,
            payment_ref=payment.reference,
        )
        lifecycle.hold_funds(reason="Wallet funds reserved")
        self._persist_transitions(payment, lifecycle)
        self.db.commit()

        # 3. Dispatch to biller (FundsHeld -> SentToBiller)
        lifecycle.send_to_biller(reason="Dispatching payment to biller gateway")
        self._persist_transitions(payment, lifecycle)
        self.db.commit()

        biller_res = self.biller_port.pay(
            biller_code=payment.biller_code,
            service_code=payment.service_code,
            payment_ref=payment.reference,
            amount=payment.bill_amount,
            input_fields=payment.input_fields,
        )

        # 4. Handle outcome: CONFIRMED | ACCEPTED | REFUSED | TIMEOUT
        if biller_res.status == BillerPayStatus.CONFIRMED:
            self._complete_payment(payment, lifecycle, biller_res.biller_ref, "Biller confirmed payment")
        elif biller_res.status == BillerPayStatus.ACCEPTED:
            # Async biller (TopUpNet) stays in SentToBiller awaiting callback (15m deadline)
            payment.biller_ref = biller_res.biller_ref
            payment.callback_deadline = self.clock.now() + self.CALLBACK_TIMEOUT
            self.db.commit()
        elif biller_res.status == BillerPayStatus.REFUSED:
            self._fail_and_refund_payment(
                payment,
                lifecycle,
                biller_res.reason or "Biller refused payment",
            )
        else:  # TIMEOUT
            timeout_now = self.clock.now()
            payment.unknown_entered_at = timeout_now
            payment.next_retry_at = timeout_now + self.FIRST_RETRY_DELAY
            payment.callback_deadline = timeout_now + self.CALLBACK_TIMEOUT
            lifecycle.timeout(reason=biller_res.reason or "Biller gateway timeout")
            self._persist_transitions(payment, lifecycle)
            self.db.commit()

        return self._to_payment_response(payment)

    def _complete_payment(
        self,
        payment: Payment,
        lifecycle: PaymentLifecycle,
        biller_ref: str | None,
        reason: str,
    ) -> None:
        self.wallet_port.capture(
            wallet_id=UUID(payment.wallet_id),
            payment_ref=payment.reference,
        )
        if payment.agent_wallet_id and payment.commission_amount > Decimal("0.00"):
            self.wallet_port.credit(
                wallet_id=UUID(payment.agent_wallet_id),
                amount=payment.commission_amount,
                reason=f"Agent commission for {payment.reference}",
            )
        payment.biller_ref = biller_ref
        lifecycle.confirm(reason=reason)
        self._persist_transitions(payment, lifecycle)
        self._audit(payment, "PAYMENT_COMPLETED", payment.total_amount, reason)
        self.db.commit()

    def _fail_and_refund_payment(
        self,
        payment: Payment,
        lifecycle: PaymentLifecycle,
        reason: str,
    ) -> None:
        payment.failure_reason = reason
        lifecycle.refuse(reason=reason)
        self.wallet_port.release(
            wallet_id=UUID(payment.wallet_id),
            payment_ref=payment.reference,
            reason=reason,
        )
        lifecycle.release_hold(reason="Auto-refunded held wallet funds after biller failure")
        self._persist_transitions(payment, lifecycle)
        self._audit(payment, "PAYMENT_REFUNDED", payment.total_amount, reason)
        self.db.commit()

    def get_payment_detail(self, reference: str) -> SupportPaymentDetailResponse:
        payment = self.db.query(Payment).filter(Payment.reference == reference).one_or_none()
        if payment is None:
            raise PaymentNotFoundError(f"Payment '{reference}' not found.")

        return SupportPaymentDetailResponse(
            reference=payment.reference,
            status=payment.status,
            bill_amount=payment.bill_amount,
            fee_amount=payment.fee_amount,
            total_amount=payment.total_amount,
            commission_amount=payment.commission_amount,
            failure_reason=payment.failure_reason,
            biller_ref=payment.biller_ref,
            created_at=payment.created_at,
            customer_id=payment.customer_id,
            agent_id=payment.agent_id,
            biller_code=payment.biller_code,
            retry_count=payment.retry_count,
            state_history=[
                StateHistoryItem(
                    from_state=h.from_state,
                    to_state=h.to_state,
                    reason=h.reason,
                    created_at=h.created_at,
                )
                for h in payment.state_history
            ],
        )

    def _to_payment_response(self, payment: Payment) -> PaymentResponse:
        return PaymentResponse(
            reference=payment.reference,
            status=payment.status,
            bill_amount=payment.bill_amount,
            fee_amount=payment.fee_amount,
            total_amount=payment.total_amount,
            commission_amount=payment.commission_amount,
            failure_reason=payment.failure_reason,
            biller_ref=payment.biller_ref,
            created_at=payment.created_at,
        )
