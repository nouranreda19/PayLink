
from decimal import Decimal

import pytest

from app.integrations.top_up.simulator import SimulatedTopUpAdapter
from app.shared.ports.top_up_port import TopUpMethod, TopUpStatus


@pytest.mark.parametrize(
    "method",
    [TopUpMethod.CARD, TopUpMethod.AGENT_CASH],
)
@pytest.mark.parametrize(
    ("should_succeed", "expected_status"),
    [
        (True, TopUpStatus.SUCCESS),
        (False, TopUpStatus.FAILED),
    ],
)
def test_simulated_top_up_supports_both_methods(
    method,
    should_succeed,
    expected_status,
):
    adapter = SimulatedTopUpAdapter(should_succeed=should_succeed)

    result = adapter.process_top_up(
        method=method,
        amount=Decimal("200.00"),
    )

    assert result.status == expected_status


@pytest.mark.parametrize(
    "amount",
    [
        Decimal("0.00"),
        Decimal("-10.00"),
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
    ],
)
def test_simulated_top_up_rejects_invalid_amounts(amount):
    adapter = SimulatedTopUpAdapter()

    result = adapter.process_top_up(
        method=TopUpMethod.CARD,
        amount=amount,
    )

    assert result.status == TopUpStatus.FAILED
    assert result.reason == "Top-up amount must be positive."
