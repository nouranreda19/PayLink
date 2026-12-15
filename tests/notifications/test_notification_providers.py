
from app.modules.notifications.service.mock_providers import (
    MockPushProvider,
    MockSmsProvider,
)
from app.modules.notifications.service.provider_config import (
    NotificationProviderConfig,
)


def test_sms_provider_succeeds_by_default():
    config = NotificationProviderConfig()
    provider = MockSmsProvider(config)

    result = provider.send("+201000000000", "Payment completed")

    assert result is True
    assert len(provider.attempts) == 1


def test_sms_provider_can_simulate_failure():
    config = NotificationProviderConfig(sms_should_fail=True)
    provider = MockSmsProvider(config)

    result = provider.send("+201000000000", "Payment completed")

    assert result is False
    assert len(provider.attempts) == 1


def test_push_provider_succeeds_by_default():
    config = NotificationProviderConfig()
    provider = MockPushProvider(config)

    result = provider.send("device-token-123", "Payment completed")

    assert result is True
    assert len(provider.attempts) == 1


def test_push_provider_can_simulate_failure():
    config = NotificationProviderConfig(push_should_fail=True)
    provider = MockPushProvider(config)

    result = provider.send("device-token-123", "Payment completed")

    assert result is False
    assert len(provider.attempts) == 1


def test_provider_failure_can_be_changed_during_runtime():
    config = NotificationProviderConfig(sms_should_fail=True)
    provider = MockSmsProvider(config)

    assert provider.send("+201000000000", "Test") is False

    config.sms_should_fail = False

    assert provider.send("+201000000000", "Test") is True
