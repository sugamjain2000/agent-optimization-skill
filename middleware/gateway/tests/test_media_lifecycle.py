from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from collections.abc import Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from companion_gateway.media.lifecycle import MediaLifecycleCoordinator, MediaLifecycleError
from companion_gateway.media.registry import (
    MediaRegistration,
    MediaRole,
    MediaSessionKey,
    MediaSessionRegistry,
)


@dataclass
class _Socket:
    controls: list[dict[str, object]] = field(default_factory=list)
    close_codes: list[int] = field(default_factory=list)

    async def send_bytes(self, value: bytes) -> None:
        del value

    async def send_json(self, value: dict[str, object]) -> None:
        self.controls.append(value)

    async def close(self, code: int = 1000, reason: str | None = None) -> None:
        del reason
        self.close_codes.append(code)


@dataclass
class _Provider:
    close_count: int = 0

    async def send_audio(self, value: bytes) -> None:
        del value

    async def close(self) -> None:
        self.close_count += 1


class _Runtime:
    def __init__(self, registry: MediaSessionRegistry) -> None:
        self.registry = registry
        self.lease_guard: asyncio.Task[None] | None = None

    async def terminate_call(self, call_id: str, *, state: str) -> None:
        if self.lease_guard is not None:
            self.lease_guard.cancel()
            await asyncio.gather(self.lease_guard, return_exceptions=True)
        await self.registry.terminate_call(call_id, state=state)


async def _install_pair(
    registry: MediaSessionRegistry,
    call_id: str,
) -> tuple[list[_Socket], list[_Provider]]:
    now = datetime.now(UTC)
    sockets: list[_Socket] = []
    providers: list[_Provider] = []
    roles: tuple[MediaRole, MediaRole] = ("caller", "agent")
    for generation, role in enumerate(roles, start=1):
        key = MediaSessionKey(call_id=call_id, role=role)
        assert await registry.claim(key)
        socket = _Socket()
        provider = _Provider()
        sockets.append(socket)
        providers.append(provider)
        await registry.install(
            MediaRegistration(
                key=key,
                participant_session_id=f"{role}-session-0001",
                controller_id=f"{role}-controller",
                controller_epoch=1,
                generation=generation,
                lease_expires_at=now + timedelta(seconds=30),
                muted=False,
            ),
            socket=socket,
            provider=provider,
        )
    return sockets, providers


@pytest.mark.asyncio
async def test_cleanup_runs_on_owner_loop_and_closes_both_media_legs() -> None:
    registry = MediaSessionRegistry()
    coordinator = MediaLifecycleCoordinator(registry=registry)
    runtime = _Runtime(registry)
    coordinator.bind_runtime(runtime)
    await coordinator.start()
    sockets, providers = await _install_pair(registry, "call-00000001")
    lease_guard = asyncio.create_task(asyncio.sleep(60))
    runtime.lease_guard = lease_guard

    await asyncio.to_thread(
        coordinator.cleanup,
        call_id="call-00000001",
        terminal_state="complete",
    )

    assert registry.active_count == 0
    assert [provider.close_count for provider in providers] == [1, 1]
    assert [socket.close_codes for socket in sockets] == [[1000], [1000]]
    assert [socket.controls[-1]["state"] for socket in sockets] == ["complete", "complete"]
    assert lease_guard.cancelled()
    await coordinator.aclose()


@pytest.mark.asyncio
async def test_cleanup_settled_before_done_callback_registration_does_not_deadlock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = MediaSessionRegistry()
    coordinator = MediaLifecycleCoordinator(registry=registry)
    coordinator.bind_runtime(_Runtime(registry))
    await coordinator.start()
    _, providers = await _install_pair(registry, "call-00000001")
    schedule = asyncio.run_coroutine_threadsafe
    settled_on_return: list[bool] = []

    def schedule_and_settle(
        operation: Coroutine[Any, Any, Any],
        loop: asyncio.AbstractEventLoop,
    ) -> concurrent.futures.Future[Any]:
        # The interleaving hosted CI hit: the owner loop finishes the work
        # before the worker thread registers the in-flight done callback.
        future = schedule(operation, loop)
        concurrent.futures.wait([future], timeout=5)
        settled_on_return.append(future.done())
        return future

    monkeypatch.setattr(asyncio, "run_coroutine_threadsafe", schedule_and_settle)
    outcome: concurrent.futures.Future[None] = concurrent.futures.Future()

    def run_cleanup() -> None:
        try:
            coordinator.cleanup(call_id="call-00000001", terminal_state="failed")
        except Exception as error:
            outcome.set_exception(error)
        else:
            outcome.set_result(None)

    # A daemon thread, so a regression fails here instead of wedging a pool
    # thread that event-loop or interpreter shutdown would wait on.
    worker = threading.Thread(target=run_cleanup, daemon=True)
    worker.start()
    await asyncio.to_thread(worker.join, 5)

    assert settled_on_return == [True]
    assert not worker.is_alive(), "cleanup deadlocked re-acquiring the coordinator state lock"
    outcome.result(timeout=0)
    assert registry.active_count == 0
    assert [provider.close_count for provider in providers] == [1, 1]
    await coordinator.aclose()


@pytest.mark.asyncio
async def test_shutdown_drains_all_calls_and_rejects_late_cleanup() -> None:
    registry = MediaSessionRegistry()
    coordinator = MediaLifecycleCoordinator(registry=registry)
    coordinator.bind_runtime(_Runtime(registry))
    await coordinator.start()
    sockets, providers = await _install_pair(registry, "call-00000001")

    await coordinator.aclose()

    assert coordinator.state == "closed"
    assert registry.active_count == 0
    assert [provider.close_count for provider in providers] == [1, 1]
    assert all(socket.controls[-1]["state"] == "failed" for socket in sockets)
    with pytest.raises(MediaLifecycleError) as closed:
        await asyncio.to_thread(
            coordinator.cleanup,
            call_id="call-00000001",
            terminal_state="complete",
        )
    assert closed.value.code == "MEDIA_LIFECYCLE_NOT_RUNNING"
