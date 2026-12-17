"""Credential loading stays lazy, serialized, injected, and off-loop."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

from companion_gateway.provider.auth import AdcTokenSource


class _Credentials:
    def __init__(self) -> None:
        self.valid = False
        self.token: str | None = None
        self.refresh_threads: list[int] = []

    def refresh(self, request: Any) -> None:
        del request
        self.refresh_threads.append(threading.get_ident())
        self.token = "synthetic-token"
        self.valid = True


async def test_adc_loading_and_one_concurrent_refresh_run_off_the_event_loop() -> None:
    credentials = _Credentials()
    load_threads: list[int] = []
    loop_thread = threading.get_ident()

    def load() -> _Credentials:
        load_threads.append(threading.get_ident())
        return credentials

    source = AdcTokenSource(
        credentials_factory=load,
        request_factory=object,
    )

    tokens = await asyncio.gather(*(source.token() for _ in range(8)))

    assert tokens == ["synthetic-token"] * 8
    assert len(load_threads) == 1
    assert len(credentials.refresh_threads) == 1
    assert load_threads[0] != loop_thread
    assert credentials.refresh_threads[0] != loop_thread
