import json
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pika
import pytest

from app.modules.reconciliation.events import (
    ReconciliationCompleted,
    SettlementFileReceived,
)
from app.modules.reconciliation.publisher import ReconciliationPublisher


@pytest.fixture
def publisher():
    return ReconciliationPublisher(
        amqp_url="amqp://guest:guest@localhost:5672/%2F"
    )


@pytest.fixture
def rabbitmq():
    connection = MagicMock()
    channel = connection.channel.return_value
    connection.is_open = True

    return connection, channel


def test_publisher_uses_environment_url(monkeypatch):
    url = "amqp://test:test@localhost:5672/%2F"

    monkeypatch.setenv("RABBITMQ_URL", url)

    publisher = ReconciliationPublisher()

    assert publisher.amqp_url == url


def test_publisher_accepts_explicit_url():
    url = "amqp://test:test@localhost:5672/%2F"

    publisher = ReconciliationPublisher(amqp_url=url)

    assert publisher.amqp_url == url


def test_publish_settlement_received(publisher, rabbitmq):
    connection, channel = rabbitmq

    file_id = str(uuid4())

    event = SettlementFileReceived(
        settlement_file_id=file_id,
    )

    with patch.object(
        publisher,
        "_get_connection",
        return_value=connection,
    ):
        publisher.publish_settlement_received(event)

    channel.basic_publish.assert_called_once()

    arguments = channel.basic_publish.call_args.kwargs
    payload = json.loads(arguments["body"])

    assert arguments["exchange"] == "payment.events"
    assert arguments["routing_key"] == "settlement.file.received"
    assert payload["event_type"] == "SettlementFileReceived"
    assert payload["settlement_file_id"] == file_id
    assert arguments["mandatory"] is True


def test_publish_reconciliation_completed(publisher, rabbitmq):
    connection, channel = rabbitmq

    file_id = str(uuid4())

    event = ReconciliationCompleted(
        settlement_file_id=file_id,
        total_payments=10,
        matched=8,
        discrepancies=2,
    )

    with patch.object(
        publisher,
        "_get_connection",
        return_value=connection,
    ):
        publisher.publish_reconciliation_completed(event)

    channel.basic_publish.assert_called_once()

    arguments = channel.basic_publish.call_args.kwargs
    payload = json.loads(arguments["body"])

    assert arguments["exchange"] == "payment.events"
    assert arguments["routing_key"] == "reconciliation.completed"
    assert payload["event_type"] == "ReconciliationCompleted"
    assert payload["settlement_file_id"] == file_id
    assert payload["total_payments"] == 10
    assert payload["matched"] == 8
    assert payload["discrepancies"] == 2
    assert arguments["mandatory"] is True


def test_publisher_uses_preconfigured_exchange(publisher, rabbitmq):
    connection, channel = rabbitmq

    event = SettlementFileReceived(
        settlement_file_id=str(uuid4()),
    )

    with patch.object(
        publisher,
        "_get_connection",
        return_value=connection,
    ):
        publisher.publish_settlement_received(event)

    channel.exchange_declare.assert_not_called()

    channel.basic_publish.assert_called_once()

    assert (
        channel.basic_publish.call_args.kwargs["exchange"]
        == "payment.events"
    )


def test_publisher_enables_delivery_confirmation(publisher, rabbitmq):
    connection, channel = rabbitmq

    event = SettlementFileReceived(
        settlement_file_id=str(uuid4()),
    )

    with patch.object(
        publisher,
        "_get_connection",
        return_value=connection,
    ):
        publisher.publish_settlement_received(event)

    channel.confirm_delivery.assert_called_once()


def test_publisher_sends_persistent_message(publisher, rabbitmq):
    connection, channel = rabbitmq

    event = SettlementFileReceived(
        settlement_file_id=str(uuid4()),
    )

    with patch.object(
        publisher,
        "_get_connection",
        return_value=connection,
    ):
        publisher.publish_settlement_received(event)

    arguments = channel.basic_publish.call_args.kwargs
    properties = arguments["properties"]
    payload = json.loads(arguments["body"])

    assert properties.delivery_mode == 2
    assert properties.content_type == "application/json"
    assert properties.message_id == payload["event_id"]
    assert properties.type == "SettlementFileReceived"


def test_publisher_closes_connection_after_success(
    publisher,
    rabbitmq,
):
    connection, _ = rabbitmq

    event = SettlementFileReceived(
        settlement_file_id=str(uuid4()),
    )

    with patch.object(
        publisher,
        "_get_connection",
        return_value=connection,
    ):
        publisher.publish_settlement_received(event)

    connection.close.assert_called_once()


def test_publisher_closes_connection_after_failure(
    publisher,
    rabbitmq,
):
    connection, channel = rabbitmq

    channel.basic_publish.side_effect = (
        pika.exceptions.AMQPConnectionError("Connection failed")
    )

    event = SettlementFileReceived(
        settlement_file_id=str(uuid4()),
    )

    with (
        patch.object(
            publisher,
            "_get_connection",
            return_value=connection,
        ),
        pytest.raises(pika.exceptions.AMQPConnectionError),
    ):
        publisher.publish_settlement_received(event)

    connection.close.assert_called_once()

def test_publisher_supports_environment_credentials(monkeypatch):
    monkeypatch.delenv("RABBITMQ_URL", raising=False)
    monkeypatch.setenv("RABBITMQ_USER", "test-user")
    monkeypatch.setenv("RABBITMQ_PASSWORD", "test-password")
    monkeypatch.setenv("RABBITMQ_HOST", "rabbitmq")
    monkeypatch.setenv("RABBITMQ_PORT", "5672")
    monkeypatch.setenv("RABBITMQ_VHOST", "/")

    publisher = ReconciliationPublisher()
    parameters = publisher._connection_parameters()

    assert parameters.host == "rabbitmq"
    assert parameters.port == 5672
    assert parameters.virtual_host == "/"
    assert parameters.credentials.username == "test-user"
    assert parameters.credentials.password == "test-password"


def test_publisher_handles_empty_environment_url(monkeypatch):
    monkeypatch.setenv("RABBITMQ_URL", "")
    monkeypatch.setenv("RABBITMQ_USER", "test-user")
    monkeypatch.setenv("RABBITMQ_PASSWORD", "test-password")
    monkeypatch.setenv("RABBITMQ_HOST", "rabbitmq")

    publisher = ReconciliationPublisher()
    parameters = publisher._connection_parameters()

    assert parameters.host == "rabbitmq"


def test_publisher_rejects_missing_credentials(monkeypatch):
    monkeypatch.delenv("RABBITMQ_URL", raising=False)
    monkeypatch.delenv("RABBITMQ_USER", raising=False)
    monkeypatch.delenv("RABBITMQ_PASSWORD", raising=False)

    publisher = ReconciliationPublisher()

    with pytest.raises(
        RuntimeError,
        match="RabbitMQ credentials are not configured",
    ):
        publisher._connection_parameters()


def test_explicit_url_takes_priority(monkeypatch):
    monkeypatch.setenv(
        "RABBITMQ_URL",
        "amqp://test:test@localhost:5672/%2F",
    )

    publisher = ReconciliationPublisher(
        amqp_url="amqp://test:test@rabbitmq:5672/%2F"
    )

    parameters = publisher._connection_parameters()

    assert parameters.host == "rabbitmq"