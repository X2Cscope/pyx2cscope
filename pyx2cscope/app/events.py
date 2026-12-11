"""Event bus between the backend services and the connected clients (WebSockets).

Services publish from their own threads; every subscriber is a callable that must return quickly (the
server puts the event into the asyncio queue of one WebSocket).
"""

import logging
import threading
from typing import Any, Callable, Set

Subscriber = Callable[[str, Any], None]


class EventBus:
    """Publish/subscribe for events: a topic and a JSON-serialisable payload, or bytes for binary data."""

    def __init__(self):
        """Create a bus without subscribers."""
        self._subscribers: Set[Subscriber] = set()
        self._lock = threading.Lock()

    def subscribe(self, callback: Subscriber) -> Callable[[], None]:
        """Add a subscriber.

        Args:
            callback: Called as ``callback(topic, payload)`` for every event.

        Returns:
            Callable[[], None]: Removes the subscriber again.
        """
        with self._lock:
            self._subscribers.add(callback)
        return lambda: self.unsubscribe(callback)

    def unsubscribe(self, callback: Subscriber):
        """Remove a subscriber (no error if it is not subscribed).

        Args:
            callback: The subscriber given to :meth:`subscribe`.
        """
        with self._lock:
            self._subscribers.discard(callback)

    def publish(self, topic: str, payload: Any = None):
        """Send an event to every subscriber.

        Args:
            topic: The event name, e.g. ``"watch"`` or ``"status"``.
            payload: A dict (sent as JSON) or bytes (sent as a binary WebSocket message).
        """
        with self._lock:
            subscribers = list(self._subscribers)
        for callback in subscribers:
            try:
                callback(topic, payload)
            except Exception:  # noqa: BLE001 - one broken client must not stop the others
                logging.exception("event subscriber failed")

    @property
    def subscriber_count(self) -> int:
        """Number of subscribers."""
        with self._lock:
            return len(self._subscribers)
