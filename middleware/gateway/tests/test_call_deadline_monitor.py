from __future__ import annotations

import asyncio
import threading
from collections import deque
from typing import cast

import pytest

from companion_gateway.calls.deadline import CallDeadlineMonitor
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.runtime.lifecycle import RuntimeLifecycle


class _Service:
    def __init__(self, outcomes: list[str], delays: list[float]) -> None:
        self.outcomes = deque(outcomes)
        self.delays = deque(delays)
        self.reconcile_calls = 0
        self.active_reconciles = 0
        self.max_active_reconciles = 0

    def reconcile(self) -> str:
        self.active_reconciles += 1
        self.max_active_reconciles = max(self.max_active_reconciles, self.active_reconciles)
        try:
            self.reconcile_calls += 1
            return self.outcomes.popleft()
        finally:
            self.active_reconciles -= 1

    def next_deadline_delay(self, *, maximum_seconds: float) -> float:
        assert maximum_seconds == 5
        return self.delays.popleft() if self.delays else maximum_seconds


@pytest.mark.asyncio
async def test_monitor_closes_then_reopens_admission_and_uses_bounded_deadline_sleep() -> None:
    lifecycle = RuntimeLifecycle()
    lifecycle.mark_reconciled()
    service = _Service(["incomplete", "complete"], [2.5, 5.0, 5.0])
    sleeps: list[float] = []
    second_pass = asyncio.Event()
    block = asyncio.Event()

    async def sleep(delay: float) -> None:
        sleeps.append(delay)
        if len(sleeps) < 3:
            return
        second_pass.set()
        await block.wait()

    monitor = CallDeadlineMonitor(
        service=cast(CallLifecycleService, service),
        lifecycle=lifecycle,
        sleep=sleep,
    )
    await monitor.start()
    await asyncio.wait_for(second_pass.wait(), timeout=1)

    assert service.reconcile_calls == 2
    assert service.max_active_reconciles == 1
    assert sleeps == [2.5, 5.0, 5.0]
    assert lifecycle.snapshot().state == "ready"
    assert monitor.running is True

    await monitor.aclose()
    assert monitor.running is False
    assert not any(task.get_name() == "call-deadline-monitor" for task in asyncio.all_tasks())


@pytest.mark.asyncio
async def test_monitor_failure_is_private_and_closes_admission_until_retry() -> None:
    lifecycle = RuntimeLifecycle()
    lifecycle.mark_reconciled()

    class _FailingService(_Service):
        def reconcile(self) -> str:
            self.reconcile_calls += 1
            raise RuntimeError("PRIVATE_PROVIDER_SENTINEL")

    service = _FailingService([], [5.0, 5.0])
    sleeping = asyncio.Event()
    sleep_calls = 0

    async def sleep(delay: float) -> None:
        nonlocal sleep_calls
        assert delay == 5.0
        sleep_calls += 1
        if sleep_calls == 1:
            return
        sleeping.set()
        await asyncio.Event().wait()

    monitor = CallDeadlineMonitor(
        service=cast(CallLifecycleService, service),
        lifecycle=lifecycle,
        sleep=sleep,
    )
    await monitor.start()
    await asyncio.wait_for(sleeping.wait(), timeout=1)

    assert lifecycle.snapshot().state == "reconciliation_incomplete"
    assert lifecycle.snapshot().admission == "closed"
    await monitor.aclose()


@pytest.mark.asyncio
async def test_close_joins_inflight_reconciliation_instead_of_cancelling_only() -> None:
    lifecycle = RuntimeLifecycle()
    lifecycle.mark_reconciled()
    reconcile_started = threading.Event()
    release_reconcile = threading.Event()

    class _BlockingService(_Service):
        def reconcile(self) -> str:
            reconcile_started.set()
            release_reconcile.wait()
            return "complete"

    service = _BlockingService([], [5.0])

    async def immediate_sleep(_delay: float) -> None:
        return

    monitor = CallDeadlineMonitor(
        service=cast(CallLifecycleService, service),
        lifecycle=lifecycle,
        sleep=immediate_sleep,
    )
    await monitor.start()
    assert await asyncio.to_thread(reconcile_started.wait, 1)

    close = asyncio.create_task(monitor.aclose())
    await asyncio.sleep(0)
    assert close.done() is False
    assert monitor.running is True

    release_reconcile.set()
    await asyncio.wait_for(close, timeout=1)
    assert monitor.running is False
