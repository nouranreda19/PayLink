from unittest.mock import Mock

import pytest

from app.modules.payments.commands import (
    ResolveSettlementPaymentCommand,
)
from app.modules.payments.service import PaymentService
from app.modules.payments.state_machine import PaymentStatus


@pytest.mark.parametrize("confirmed", [True, False])
def test_resolve_unknown_payment(confirmed):
    service = Mock(spec=PaymentService)
    service.db = Mock()
    service.clock = Mock()

    payment = Mock()
    payment.reference = "PAY-001"
    payment.state = PaymentStatus.UNKNOWN.value

    service.db.query.return_value.filter.return_value.one_or_none.return_value = (
        payment
    )

    command = ResolveSettlementPaymentCommand(
        service=service,
        payment_ref=payment.reference,
        confirmed=confirmed,
    )

    command.execute()

    if confirmed:
        service._complete_payment.assert_called_once()
        service._fail_and_refund_payment.assert_not_called()
    else:
        service._fail_and_refund_payment.assert_called_once()
        service._complete_payment.assert_not_called()


@pytest.mark.parametrize(
    "state",
    [
        PaymentStatus.COMPLETED,
        PaymentStatus.FAILED,
        PaymentStatus.REFUNDED,
        PaymentStatus.REJECTED,
        PaymentStatus.SENT_TO_BILLER,
    ],
)
def test_settlement_does_not_resolve_non_unknown_payment(state):
    service = Mock(spec=PaymentService)
    service.db = Mock()
    service.clock = Mock()

    payment = Mock()
    payment.reference = "PAY-002"
    payment.state = state.value

    service.db.query.return_value.filter.return_value.one_or_none.return_value = (
        payment
    )

    command = ResolveSettlementPaymentCommand(
        service=service,
        payment_ref=payment.reference,
        confirmed=True,
    )

    command.execute()

    service._complete_payment.assert_not_called()
    service._fail_and_refund_payment.assert_not_called()