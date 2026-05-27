"""In-memory async pub/sub broadcaster for SSE message fan-out."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import suppress
from typing import Any


class Broadcaster:
    """Manages per-subscriber queues for real-time message broadcasting."""

    def __init__(self, queue_maxsize: int = 0) -> None:
        self._subscribers: set[asyncio.Queue[Any]] = set()
        self._lock = asyncio.Lock()
        self._queue_maxsize = queue_maxsize

    async def subscribe(self) -> AsyncIterator[Any]:
        """
        Register a subscriber and stream messages from its private queue.

        The subscriber is always removed on disconnect/cancellation.
        """
        queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=self._queue_maxsize)

        async with self._lock:
            self._subscribers.add(queue)

        try:
            while True:
                message = await queue.get()
                yield message
        finally:
            async with self._lock:
                self._subscribers.discard(queue)

            # Drain any queued messages to release references quickly.
            with suppress(asyncio.QueueEmpty):
                while True:
                    queue.get_nowait()

    async def publish(self, message: Any) -> None:
        """Fan out a message to all active subscribers without blocking."""
        async with self._lock:
            subscribers = tuple(self._subscribers)

        stale_queues: list[asyncio.Queue[Any]] = []
        for queue in subscribers:
            try:
                queue.put_nowait(message)
            except asyncio.QueueFull:
                # Backpressure policy: drop slow subscribers.
                stale_queues.append(queue)
            except RuntimeError:
                # Queue became unusable while publishing.
                stale_queues.append(queue)

        if stale_queues:
            async with self._lock:
                for queue in stale_queues:
                    self._subscribers.discard(queue)
