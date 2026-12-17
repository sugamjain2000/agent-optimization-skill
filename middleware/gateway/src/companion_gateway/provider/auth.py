"""Lazy, concurrency-safe credentials for Agent Assist REST calls.

ADC discovery and refresh are synchronous in ``google-auth``. Both stay
behind an injected blocking boundary and run in a worker thread; importing the
module or constructing a token source never reads workstation credentials.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from typing import Any

import google.auth
import google.auth.transport.requests

_SCOPE = "https://www.googleapis.com/auth/cloud-platform"


def _default_credentials() -> Any:
    credentials, _ = google.auth.default(scopes=[_SCOPE])
    return credentials


class AdcTokenSource:
    """Load ADC once and serialize refreshes without blocking the event loop."""

    def __init__(
        self,
        *,
        credentials_factory: Callable[[], Any] = _default_credentials,
        request_factory: Callable[[], Any] = google.auth.transport.requests.Request,
    ) -> None:
        self._credentials_factory = credentials_factory
        self._request_factory = request_factory
        self._async_lock = asyncio.Lock()
        self._lock = threading.Lock()
        self._credentials: Any = None

    def _token_blocking(self) -> str:
        with self._lock:
            if self._credentials is None:
                self._credentials = self._credentials_factory()
            if not self._credentials.valid:
                self._credentials.refresh(self._request_factory())
            token = self._credentials.token
        if not token:
            raise RuntimeError("ADC produced no access token")
        return str(token)

    async def token(self) -> str:
        """Return a usable token while all blocking work runs off-loop."""

        async with self._async_lock:
            return await asyncio.to_thread(self._token_blocking)
