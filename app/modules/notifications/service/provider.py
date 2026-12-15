from typing import Protocol


class NotificationProvider(Protocol):
    """Interface for notification delivery providers."""

    def send(
        self,
        recipient: str,
        message: str,
    ) -> bool:
        """Send a notification and return whether delivery succeeded."""
        ...