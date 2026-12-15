from abc import ABC, abstractmethod
from typing import Any


class PaymentEventPublisherPort(ABC):
    """Port for publishing domain events when a payment reaches a terminal outcome."""

    @abstractmethod
    def publish(self, routing_key: str, payload: dict[str, Any]) -> None:
        ...


class NoOpEventPublisher(PaymentEventPublisherPort):
    """In-memory / safe fallback publisher that records events without a live broker."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def publish(self, routing_key: str, payload: dict[str, Any]) -> None:
        self.events.append((routing_key, payload))
