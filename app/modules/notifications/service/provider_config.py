from dataclasses import dataclass


@dataclass
class NotificationProviderConfig:
    """Configuration for simulating notification provider failures."""

    sms_should_fail: bool = False
    push_should_fail: bool = False
