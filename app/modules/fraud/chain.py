from app.modules.fraud.context import FraudContext
from app.modules.fraud.rules import FraudRule
from app.shared.ports.fraud_port import FraudCheckResult


class FraudChain:

    def __init__(self, rules: list[FraudRule]) -> None:
        self.rules = rules

    def check(self, context: FraudContext) -> FraudCheckResult:

        for rule in self.rules:
            result = rule.check(context)

            if not result.passed:
                return result

        return FraudCheckResult(passed=True)