from unittest.mock import Mock

from app.modules.fraud.chain import FraudChain
from app.shared.ports.fraud_port import FraudCheckResult


def test_chain_passes_when_all_rules_pass():
    first_rule = Mock()
    second_rule = Mock()

    first_rule.check.return_value = FraudCheckResult(passed=True)
    second_rule.check.return_value = FraudCheckResult(passed=True)

    chain = FraudChain([first_rule, second_rule])
    context = Mock()

    result = chain.check(context)

    assert result.passed is True
    assert result.reason is None

    first_rule.check.assert_called_once_with(context)
    second_rule.check.assert_called_once_with(context)


def test_chain_stops_when_rule_fails():
    first_rule = Mock()
    second_rule = Mock()
    third_rule = Mock()

    first_rule.check.return_value = FraudCheckResult(passed=True)

    second_rule.check.return_value = FraudCheckResult(
        passed=False,
        reason="Daily payment limit exceeded.",
    )

    chain = FraudChain([first_rule, second_rule, third_rule])
    context = Mock()

    result = chain.check(context)

    assert result.passed is False
    assert result.reason == "Daily payment limit exceeded."

    first_rule.check.assert_called_once_with(context)
    second_rule.check.assert_called_once_with(context)
    third_rule.check.assert_not_called()


def test_chain_executes_rules_in_order():
    execution_order = []

    first_rule = Mock()
    second_rule = Mock()

    def first_check(context):
        execution_order.append("first")
        return FraudCheckResult(passed=True)

    def second_check(context):
        execution_order.append("second")
        return FraudCheckResult(passed=True)

    first_rule.check.side_effect = first_check
    second_rule.check.side_effect = second_check

    chain = FraudChain([first_rule, second_rule])

    chain.check(Mock())

    assert execution_order == ["first", "second"]