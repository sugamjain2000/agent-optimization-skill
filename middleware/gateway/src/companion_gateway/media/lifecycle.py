"""Owner-loop bridge for call lifecycle cleanup of process-local media."""

from __future__ import annotations

import asyncio
import concurrent.futures
import re
import threading
from collections.abc import Coroutine
from typing import Any, Literal, Protocol, TypeVar

from companion_gateway.media.registry import MediaSessionRegistry

T = TypeVar("T")
LifecycleState = Literal["new", "running", "closing", "closed"]
TerminalState = Literal["complete", "failed"]
_SAFE_CALL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")


class MediaLifecycleError(RuntimeError):
    """Bounded coordinator failure with no session or provider detail."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"media lifecycle error: {code}")


class MediaRuntimePort(Protocol):
    registry: MediaSessionRegistry

    async def terminate_call(self, call_id: str, *, state: TerminalState) -> None: ...


class MediaLifecycleCoordinator:
    """Bridge sync call handlers onto the registry's single owner loop."""

    def __init__(
        self,
        *,
        registry: MediaSessionRegistry,
        operation_timeout_seconds: float = 5.0,
        shutdown_timeout_seconds: float = 15.0,
    ) -> None:
        if not 0 < operation_timeout_seconds <= 30:
            raise ValueError("media lifecycle operation timeout is invalid")
        if not 0 < shutdown_timeout_seconds <= 120:
            raise ValueError("media lifecycle shutdown timeout is invalid")
        self.registry = registry
        self._operation_timeout_seconds = operation_timeout_seconds
        self._shutdown_timeout_seconds = shutdown_timeout_seconds
        self._state: LifecycleState = "new"
        self._owner_loop: asyncio.AbstractEventLoop | None = None
        self._state_lock = threading.Lock()
        self._inflight: set[concurrent.futures.Future[Any]] = set()
        self._runtime: MediaRuntimePort | None = None

    @property
    def state(self) -> LifecycleState:
        with self._state_lock:
            return self._state

    @property
    def runtime(self) -> MediaRuntimePort | None:
        return self._runtime

    def bind_runtime(self, runtime: MediaRuntimePort) -> None:
        """Bind the exact media service before the application lifespan starts."""

        with self._state_lock:
            if self._state != "new" or self._runtime is not None or runtime.registry is not self.registry:
                raise MediaLifecycleError("MEDIA_LIFECYCLE_BINDING_CONFLICT")
            self._runtime = runtime

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        with self._state_lock:
            if self._state == "running":
                if self._owner_loop is not loop:
                    raise MediaLifecycleError("MEDIA_LIFECYCLE_LOOP_MISMATCH")
                return
            if self._state != "new":
                raise MediaLifecycleError("MEDIA_LIFECYCLE_NOT_RUNNING")
            if self._runtime is None:
                raise MediaLifecycleError("MEDIA_LIFECYCLE_NOT_BOUND")
            self._owner_loop = loop
            self._state = "running"

    def cleanup(self, *, call_id: str, terminal_state: TerminalState) -> None:
        if _SAFE_CALL_ID.fullmatch(call_id) is None or terminal_state not in {
            "complete",
            "failed",
        }:
            raise MediaLifecycleError("MEDIA_LIFECYCLE_INPUT_INVALID")
        self._submit(self._terminate_call(call_id, terminal_state=terminal_state))

    async def aclose(self) -> None:
        loop = asyncio.get_running_loop()
        with self._state_lock:
            owner_loop = self._owner_loop
            if owner_loop is not None and owner_loop is not loop:
                raise MediaLifecycleError("MEDIA_LIFECYCLE_LOOP_MISMATCH")
            if self._state == "closed":
                return
            if self._state == "new":
                raise MediaLifecycleError("MEDIA_LIFECYCLE_NOT_RUNNING")
            if self._state == "closing":
                raise MediaLifecycleError("MEDIA_LIFECYCLE_CLOSE_IN_PROGRESS")
            self._state = "closing"
            accepted = tuple(self._inflight)

        cancellation: asyncio.CancelledError | None = None
        wrapped = tuple(asyncio.wrap_future(future) for future in accepted)
        try:
            if wrapped:
                _, pending = await asyncio.wait(
                    wrapped,
                    timeout=self._shutdown_timeout_seconds,
                )
                for pending_future in pending:
                    pending_future.cancel()
                if pending:
                    await asyncio.sleep(0)
        except asyncio.CancelledError as error:
            cancellation = error
            for future in accepted:
                future.cancel()
            await asyncio.sleep(0)

        drain_task = asyncio.create_task(self._drain_registry())
        drain_failed = False
        try:
            await asyncio.wait_for(
                asyncio.shield(drain_task),
                timeout=self._shutdown_timeout_seconds,
            )
        except asyncio.CancelledError as error:
            cancellation = cancellation or error
            try:
                await asyncio.wait_for(
                    asyncio.shield(drain_task),
                    timeout=self._shutdown_timeout_seconds,
                )
            except Exception:
                drain_task.cancel()
                drain_failed = True
        except Exception:
            drain_task.cancel()
            drain_failed = True
        finally:
            with self._state_lock:
                self._state = "closed"
        if drain_failed:
            raise MediaLifecycleError("MEDIA_LIFECYCLE_CLOSE_FAILED")
        if cancellation is not None:
            raise cancellation

    async def _drain_registry(self) -> None:
        for call_id in self.registry.active_call_ids:
            await self._terminate_call(call_id, terminal_state="failed")
        await self.registry.close_all()

    async def _terminate_call(
        self,
        call_id: str,
        *,
        terminal_state: TerminalState,
    ) -> None:
        runtime = self._runtime
        if runtime is None:
            raise MediaLifecycleError("MEDIA_LIFECYCLE_NOT_BOUND")
        await runtime.terminate_call(call_id, state=terminal_state)

    def _submit(self, operation: Coroutine[Any, Any, T]) -> T:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            operation.close()
            raise MediaLifecycleError("MEDIA_LIFECYCLE_CONTEXT_INVALID")

        with self._state_lock:
            loop = self._owner_loop
            if self._state != "running" or loop is None or not loop.is_running():
                operation.close()
                raise MediaLifecycleError("MEDIA_LIFECYCLE_NOT_RUNNING")
            try:
                future = asyncio.run_coroutine_threadsafe(operation, loop)
            except RuntimeError:
                operation.close()
                raise MediaLifecycleError("MEDIA_LIFECYCLE_NOT_RUNNING") from None
            self._inflight.add(future)
        # Register outside the lock: when the owner loop has already finished
        # the work, the callback runs inline here and takes the same lock.
        future.add_done_callback(self._discard_inflight)
        try:
            return future.result(timeout=self._operation_timeout_seconds)
        except (concurrent.futures.TimeoutError, concurrent.futures.CancelledError):
            future.cancel()
            raise MediaLifecycleError("MEDIA_LIFECYCLE_OUTCOME_UNKNOWN") from None

    def _discard_inflight(self, future: concurrent.futures.Future[Any]) -> None:
        with self._state_lock:
            self._inflight.discard(future)


__all__ = ["MediaLifecycleCoordinator", "MediaLifecycleError", "MediaRuntimePort"]
