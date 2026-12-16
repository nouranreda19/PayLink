
from app.modules.notifications.service.provider_config import (
    NotificationProviderConfig,
)


class MockSmsProvider:
    """Simulates SMS delivery."""

    def __init__(self, config: NotificationProviderConfig) -> None:
        self.config = config
        self.attempts: list[tuple[str, str]] = []

    def send(self, recipient: str, message: str) -> bool:
        self.attempts.append((recipient, message))
        return not self.config.sms_should_fail


class MockPushProvider:
    """Simulates push notification delivery."""

    def __init__(self, config: NotificationProviderConfig) -> None:
        self.config = config
        self.attempts: list[tuple[str, str]] = []

    def send(self, recipient: str, message: str) -> bool:
        self.attempts.append((recipient, message))
        return not self.config.push_should_fail

class MockEmailProvider:
    """Simulates email notification delivery."""

    def __init__(self, config: NotificationProviderConfig) -> None:
        self.config = config
        self.attempts: list[tuple[str, str]] = []

    def send(self, recipient: str, message: str) -> bool:
        self.attempts.append((recipient, message))
        return not self.config.email_should_fail
