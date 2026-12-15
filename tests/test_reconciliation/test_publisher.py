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


def test_publisher_declares_durable_exchange(publisher, rabbitmq):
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

    channel.exchange_declare.assert_called_once_with(
        exchange="payment.events",
        exchange_type="topic",
        durable=True,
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