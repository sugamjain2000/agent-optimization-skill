"""One application-owned monitor for accepted-call deadlines.

The durable ``accepted_at`` timestamp remains authoritative.  This task only
wakes reconciliation when no browser traffic is present; request paths invoke
the same serialized reconciliation before provider-bearing work.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress

from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.runtime.lifecycle import RuntimeLifecycle

AsyncSleep = Callable[[float], Awaitable[None]]


class CallDeadlineMonitor:
    """Reconcile the one-room lifecycle without polling faster than necessary."""

    def __init__(
        self,
        *,
        service: CallLifecycleService,
        lifecycle: RuntimeLifecycle,
        sleep: AsyncSleep = asyncio.sleep,
        retry_interval_seconds: float = 5.0,
    ) -> None:
        if not 0 < retry_interval_seconds <= 60:
            raise ValueError("call deadline retry interval is invalid")
        self._service = service
        self._lifecycle = lifecycle
        self._sleep = sleep
        self._retry_interval_seconds = retry_interval_seconds
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    @property
    def running(self) -> bool:
        task = self._task
        return task is not None and not task.done()

    async def start(self) -> None:
        if self._task is not None:
            raise RuntimeError("call deadline monitor already started")
        self._stop = asyncio.Event()
        self._task = asyncio.create_task(self._run(), name="call-deadline-monitor")
        await asyncio.sleep(0)

    async def aclose(self) -> None:
        task = self._task
        if task is None:
            return
        self._stop.set()
        # A running reconciliation is not cancelled: asyncio cannot stop the
        # worker behind ``to_thread``. Provider work is already bounded by the
        # lifecycle adapter, so waiting preserves teardown ordering and avoids
        # closing media/provider owners beneath a live terminal reconciliation.
        await task
        self._task = None

    async def _run(self) -> None:
        while not self._stop.is_set():
            if self._lifecycle.snapshot().state != "ready":
                delay = self._retry_interval_seconds
            else:
                try:
                    delay = self._service.next_deadline_delay(
                        maximum_seconds=self._retry_interval_seconds,
                    )
                except Exception:
                    delay = self._retry_interval_seconds
            if await self._sleep_or_stop(delay):
                return
            complete = False
            try:
                outcome = await asyncio.to_thread(self._service.reconcile)
                complete = outcome == "complete"
            except Exception:
                complete = False
            self._lifecycle.observe_reconciliation(complete=complete)

    async def _sleep_or_stop(self, delay: float) -> bool:
        sleep_task: asyncio.Future[None] = asyncio.ensure_future(self._sleep(delay))
        stop_task: asyncio.Future[None] = asyncio.ensure_future(self._wait_for_stop())
        done, pending = await asyncio.wait(
            {sleep_task, stop_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
        for task in pending:
            with suppress(asyncio.CancelledError):
                await task
        if sleep_task in done:
            await sleep_task
        return stop_task in done

    async def _wait_for_stop(self) -> None:
        await self._stop.wait()


__all__ = ["CallDeadlineMonitor"]
