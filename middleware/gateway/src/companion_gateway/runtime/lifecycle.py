"""Process lifecycle truth and shared new-call admission fencing."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal

from companion_gateway.calls.models import CallLifecycleError

ReconciliationState = Literal["pending", "complete", "incomplete", "failed"]
DrainState = Literal["accepting", "draining", "timed_out", "stopped"]
RuntimeState = Literal[
    "starting",
    "ready",
    "reconciliation_incomplete",
    "reconciliation_failed",
    "draining",
    "drain_timeout",
    "stopped",
]
AdmissionState = Literal["accepting", "closed"]


@dataclass(frozen=True, slots=True)
class RuntimeLifecycleSnapshot:
    """Categorical process state safe for readiness responses and logs."""

    state: RuntimeState
    reconciliation: ReconciliationState
    admission: AdmissionState


class RuntimeLifecycle:
    """Own startup reconciliation truth and stop new billable call work."""

    def __init__(self) -> None:
        self._reconciliation: ReconciliationState = "pending"
        self._drain: DrainState = "accepting"
        self._inflight_new_calls = 0
        self._condition = threading.Condition()

    def snapshot(self) -> RuntimeLifecycleSnapshot:
        with self._condition:
            reconciliation = self._reconciliation
            drain = self._drain
        if drain == "stopped":
            state: RuntimeState = "stopped"
        elif drain == "draining":
            state = "draining"
        elif drain == "timed_out":
            state = "drain_timeout"
        elif reconciliation == "complete":
            state = "ready"
        elif reconciliation == "incomplete":
            state = "reconciliation_incomplete"
        elif reconciliation == "failed":
            state = "reconciliation_failed"
        else:
            state = "starting"
        return RuntimeLifecycleSnapshot(
            state=state,
            reconciliation=reconciliation,
            admission="accepting" if state == "ready" else "closed",
        )

    def mark_reconciled(self) -> None:
        with self._condition:
            if self._drain != "accepting" or self._reconciliation != "pending":
                raise RuntimeError("runtime startup reconciliation transition is invalid")
            self._reconciliation = "complete"

    def mark_reconciliation_incomplete(self) -> None:
        with self._condition:
            if self._reconciliation == "complete":
                raise RuntimeError("runtime startup reconciliation transition is invalid")
            self._reconciliation = "incomplete"

    def mark_reconciliation_failed(self) -> None:
        with self._condition:
            if self._reconciliation == "complete":
                raise RuntimeError("runtime startup reconciliation transition is invalid")
            self._reconciliation = "failed"

    def observe_reconciliation(self, *, complete: bool) -> None:
        """Apply a post-start reconciliation result while admission is open.

        Deadline cleanup uncertainty closes admission immediately.  A later
        complete pass is the only transition that reopens it.  Shutdown owns
        the drain state, so a late monitor observation cannot reopen admission.
        """

        with self._condition:
            if self._drain != "accepting":
                return
            self._reconciliation = "complete" if complete else "incomplete"

    def begin_drain(self, *, timeout_seconds: float = 15.0) -> bool:
        """Atomically close admission and wait boundedly for accepted work."""

        if not 0 < timeout_seconds <= 120:
            raise ValueError("runtime drain timeout is invalid")
        deadline = time.monotonic() + timeout_seconds
        with self._condition:
            if self._drain == "stopped":
                return True
            if self._drain == "timed_out":
                return False
            if self._drain == "accepting":
                self._drain = "draining"
            while self._inflight_new_calls:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._drain = "timed_out"
                    return False
                self._condition.wait(timeout=remaining)
            return True

    def finish_shutdown(self) -> None:
        with self._condition:
            if self._drain != "draining" or self._inflight_new_calls:
                raise RuntimeError("runtime shutdown completed without a successful drain")
            self._drain = "stopped"

    @contextmanager
    def new_call_lease(self) -> Iterator[None]:
        """Hold admission across reservation, provider work, and durable commit."""

        with self._condition:
            state = self.snapshot().state
            if state != "ready":
                if state in {"draining", "drain_timeout", "stopped"}:
                    raise CallLifecycleError(
                        503,
                        "RUNTIME_DRAINING",
                        "New calls are unavailable while the service is draining.",
                    )
                raise CallLifecycleError(
                    503,
                    "RUNTIME_NOT_READY",
                    "New calls are unavailable until the service is ready.",
                )
            self._inflight_new_calls += 1
        try:
            yield
        finally:
            with self._condition:
                self._inflight_new_calls -= 1
                if self._inflight_new_calls == 0:
                    self._condition.notify_all()


__all__ = ["RuntimeLifecycle", "RuntimeLifecycleSnapshot"]
