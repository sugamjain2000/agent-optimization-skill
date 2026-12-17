"""Per-conversation locks for provider turn and inquiry submissions.

Replaces process-wide locks so different conversations do not block each other,
while turns and inquiries within the same conversation execute sequentially in
transcript order.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager


class ConversationSubmissionLocks:
    """Process-local per-conversation locks for provider turn and inquiry submissions."""

    def __init__(self) -> None:
        self._global_lock = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}

    def _get_lock(self, conversation_id: str) -> threading.Lock:
        with self._global_lock:
            lock = self._locks.get(conversation_id)
            if lock is None:
                lock = threading.Lock()
                self._locks[conversation_id] = lock
            return lock

    @contextmanager
    def hold(self, conversation_id: str, *, timeout: float | None = None) -> Iterator[None]:
        lock = self._get_lock(conversation_id)
        acquired = lock.acquire(timeout=-1 if timeout is None else timeout)
        if not acquired:
            raise TimeoutError(f"submission lock for conversation {conversation_id} timed out after {timeout}s")
        try:
            yield
        finally:
            lock.release()

    @asynccontextmanager
    async def hold_async(self, conversation_id: str, *, timeout: float | None = None) -> AsyncIterator[None]:
        lock = self._get_lock(conversation_id)

        def _acquire() -> bool:
            return lock.acquire(timeout=-1 if timeout is None else timeout)

        acquired = await asyncio.to_thread(_acquire)
        if not acquired:
            raise TimeoutError(f"submission lock for conversation {conversation_id} timed out after {timeout}s")
        try:
            yield
        finally:
            lock.release()
