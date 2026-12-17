from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Any

import pytest

from companion_gateway.calls.models import (
    AuthorizedActor,
    CallLifecycleError,
    CallLifecycleSettings,
    PairedBinding,
    ProviderBindingRecord,
    RoomPair,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.provider.dialogflow import (
    ProviderBinding,
    ProviderMessageSubmission,
    ProviderOutcomeUnknown,
    deterministic_conversation_id,
)
from companion_gateway.provider.lifecycle_adapter import (
    DialogflowProviderLifecycleAdapter,
    ProviderLifecycleAdapterError,
)
from companion_gateway.provider_events.repository import (
    ProviderCorrelationPending,
    ProviderEventRepository,
)
from companion_gateway.runtime.documents import InMemoryDocumentBackend

PROJECT = "demo-project"
LOCATION = "us-central1"
PROFILE = f"projects/{PROJECT}/locations/{LOCATION}/conversationProfiles/demo-profile"
CALL_ID = "call-00000001"


def _binding(*, conversation_id: str = deterministic_conversation_id(CALL_ID)) -> ProviderBinding:
    conversation_name = f"projects/{PROJECT}/locations/{LOCATION}/conversations/{conversation_id}"
    return ProviderBinding(
        conversation_id=conversation_id,
        conversation_name=conversation_name,
        agent_participant_id="agent-participant-0001",
        agent_participant_name=f"{conversation_name}/participants/agent-participant-0001",
        caller_participant_id="caller-participant-0001",
        caller_participant_name=f"{conversation_name}/participants/caller-participant-0001",
    )


class _Client:
    def __init__(self) -> None:
        self.conversation_profile_name = PROFILE
        self.binding = _binding()
        self.setup_calls: list[str] = []
        self.reconcile_calls: list[str] = []
        self.complete_calls: list[str] = []
        self.cleanup_calls: list[str] = []
        self.cleanup_result = True
        self.closed = False
        self.running_loop: asyncio.AbstractEventLoop | None = None
        self.setup_error: Exception | None = None
        self.setup_started: asyncio.Event | None = None
        self.release_setup: asyncio.Event | None = None
        self.setup_cancelled: asyncio.Event | None = None
        self.message_calls: list[tuple[str, str, str, datetime]] = []
        self.message_conversation_override: str | None = None
        self.message_name_override: str | None = None

    async def setup(self, call_id: str) -> ProviderBinding:
        self.running_loop = asyncio.get_running_loop()
        self.setup_calls.append(call_id)
        if self.setup_started is not None:
            self.setup_started.set()
        if self.release_setup is not None:
            try:
                await self.release_setup.wait()
            except asyncio.CancelledError:
                if self.setup_cancelled is not None:
                    self.setup_cancelled.set()
                raise
        if self.setup_error is not None:
            raise self.setup_error
        return self.binding

    async def reconcile_setup(self, call_id: str) -> ProviderBinding:
        self.running_loop = asyncio.get_running_loop()
        self.reconcile_calls.append(call_id)
        return self.binding

    async def complete_conversation(self, conversation_name: str) -> dict[str, object]:
        self.running_loop = asyncio.get_running_loop()
        self.complete_calls.append(conversation_name)
        return {}

    async def cleanup_orphan(self, call_id: str) -> bool:
        self.running_loop = asyncio.get_running_loop()
        self.cleanup_calls.append(call_id)
        return self.cleanup_result

    async def send_human_message(
        self,
        participant_name: str,
        text: str,
        *,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderMessageSubmission:
        del language_code
        self.running_loop = asyncio.get_running_loop()
        self.message_calls.append((participant_name, text, request_id, message_send_time))
        conversation_name = (
            self.message_conversation_override or participant_name.rsplit("/participants/", 1)[0]
        )
        return ProviderMessageSubmission(
            provider_conversation_name=conversation_name,
            provider_message_name=(
                self.message_name_override or f"{conversation_name}/messages/{request_id}"
            ),
        )

    async def aclose(self) -> None:
        self.running_loop = asyncio.get_running_loop()
        self.closed = True


class _Bindings:
    def __init__(self, repository: ProviderEventRepository) -> None:
        self.repository = repository
        self.after_register: Callable[[], None] | None = None
        self.after_message_register: Callable[[], None] | None = None
        self.register_calls = 0
        self.message_register_calls: list[tuple[str, str, str, str | None, str | None]] = []

    def register_binding(
        self,
        *,
        application_conversation_id: str,
        conversation_profile_name: str,
        binding: ProviderBinding,
    ) -> object:
        self.register_calls += 1
        result = self.repository.register_binding(
            application_conversation_id=application_conversation_id,
            conversation_profile_name=conversation_profile_name,
            binding=binding,
        )
        if self.after_register is not None:
            self.after_register()
        return result

    def resolve_binding(self, application_conversation_id: str) -> ProviderBinding:
        return self.repository.resolve_binding(application_conversation_id)

    def register_message_correlation(
        self,
        *,
        application_conversation_id: str,
        provider_conversation_name: str,
        provider_message_name: str,
        operation_id: str | None,
        inquiry_id: str | None,
    ) -> object:
        self.message_register_calls.append(
            (
                application_conversation_id,
                provider_conversation_name,
                provider_message_name,
                operation_id,
                inquiry_id,
            )
        )
        result = self.repository.register_message_correlation(
            application_conversation_id=application_conversation_id,
            provider_conversation_name=provider_conversation_name,
            provider_message_name=provider_message_name,
            operation_id=operation_id,
            inquiry_id=inquiry_id,
        )
        if self.after_message_register is not None:
            self.after_message_register()
        return result


def _adapter(
    client: _Client,
    bindings: _Bindings | None = None,
) -> tuple[DialogflowProviderLifecycleAdapter, _Bindings]:
    repository = ProviderEventRepository(
        InMemoryDocumentBackend(),
        namespace="demo",
        project_id=PROJECT,
        location_id=LOCATION,
    )
    binding_store = bindings or _Bindings(repository)
    return (
        DialogflowProviderLifecycleAdapter(client=client, bindings=binding_store),
        binding_store,
    )


@pytest.mark.asyncio
async def test_worker_thread_calls_run_on_explicit_owner_loop_and_register_exact_binding() -> None:
    client = _Client()
    adapter, bindings = _adapter(client)
    owner_loop = asyncio.get_running_loop()
    await adapter.start()

    result = await asyncio.to_thread(adapter.setup, call_id=CALL_ID, modality="chat")

    assert result == ProviderBindingRecord.model_validate(client.binding, from_attributes=True)
    assert client.running_loop is owner_loop
    assert bindings.repository.resolve_binding(CALL_ID) == client.binding
    assert bindings.register_calls == 1
    assert "projects/" not in repr(adapter)
    await adapter.aclose()


@pytest.mark.asyncio
async def test_message_bridge_rejects_returned_message_from_another_conversation() -> None:
    client = _Client()
    adapter, _ = _adapter(client)
    await adapter.start()
    binding = await asyncio.to_thread(adapter.setup, call_id=CALL_ID, modality="chat")
    client.message_conversation_override = (
        f"projects/{PROJECT}/locations/{LOCATION}/conversations/other-conversation"
    )

    with pytest.raises(ProviderLifecycleAdapterError) as raised:
        await asyncio.to_thread(
            adapter.send_human_message,
            call_id=CALL_ID,
            binding=binding,
            role="caller",
            text="Bounded synthetic text.",
            request_id="request-message-0001",
            message_send_time=datetime(2026, 8, 29, 17, 30, tzinfo=UTC),
        )

    assert raised.value.code == "PROVIDER_MESSAGE_RESOURCE_CONFLICT"
    assert "other-conversation" not in str(raised.value)
    await adapter.aclose()


@pytest.mark.asyncio
async def test_message_bridge_rejects_empty_or_nested_provider_message_tail() -> None:
    for suffix in ("", "nested/child"):
        client = _Client()
        adapter, _ = _adapter(client)
        await adapter.start()
        binding = await asyncio.to_thread(adapter.setup, call_id=CALL_ID, modality="chat")
        client.message_name_override = f"{binding.conversation_name}/messages/{suffix}"

        with pytest.raises(ProviderLifecycleAdapterError) as raised:
            await asyncio.to_thread(
                adapter.send_human_message,
                call_id=CALL_ID,
                binding=binding,
                role="caller",
                text="Bounded synthetic text.",
                request_id="request-message-0001",
                message_send_time=datetime(2026, 8, 29, 17, 30, tzinfo=UTC),
            )

        assert raised.value.code == "PROVIDER_MESSAGE_RESOURCE_CONFLICT"
        await adapter.aclose()


@pytest.mark.asyncio
async def test_sync_port_fails_closed_before_start_and_from_any_event_loop_context() -> None:
    client = _Client()
    adapter, _ = _adapter(client)

    with pytest.raises(ProviderLifecycleAdapterError) as before_start:
        await asyncio.to_thread(adapter.setup, call_id=CALL_ID, modality="chat")
    assert before_start.value.code == "PROVIDER_LIFECYCLE_NOT_RUNNING"

    await adapter.start()
    with pytest.raises(ProviderLifecycleAdapterError) as owner_context:
        adapter.setup(call_id=CALL_ID, modality="chat")
    assert owner_context.value.code == "PROVIDER_LIFECYCLE_CONTEXT_INVALID"

    def call_from_wrong_loop() -> str:
        async def invoke() -> str:
            with pytest.raises(ProviderLifecycleAdapterError) as wrong_context:
                adapter.reconcile_setup(call_id=CALL_ID, modality="chat")
            return wrong_context.value.code

        return asyncio.run(invoke())

    assert await asyncio.to_thread(call_from_wrong_loop) == "PROVIDER_LIFECYCLE_CONTEXT_INVALID"
    assert client.setup_calls == []
    assert client.reconcile_calls == []
    await adapter.aclose()


@pytest.mark.asyncio
async def test_malformed_provider_family_is_rejected_and_orphan_cleanup_runs() -> None:
    client = _Client()
    malformed = _binding()
    client.binding = ProviderBinding(
        conversation_id=malformed.conversation_id,
        conversation_name=malformed.conversation_name,
        agent_participant_id=malformed.agent_participant_id,
        agent_participant_name=(
            f"projects/{PROJECT}/locations/{LOCATION}/conversations/other-conversation/"
            "participants/agent-participant-0001"
        ),
        caller_participant_id=malformed.caller_participant_id,
        caller_participant_name=malformed.caller_participant_name,
    )
    adapter, bindings = _adapter(client)
    await adapter.start()

    with pytest.raises(ProviderLifecycleAdapterError) as raised:
        await asyncio.to_thread(adapter.setup, call_id=CALL_ID, modality="chat")

    assert raised.value.code == "PROVIDER_BINDING_INVALID"
    assert "projects/" not in str(raised.value)
    assert client.cleanup_calls == [CALL_ID]
    assert bindings.register_calls == 0
    with pytest.raises(ProviderCorrelationPending):
        bindings.repository.resolve_binding(CALL_ID)
    await adapter.aclose()


@pytest.mark.asyncio
async def test_lost_registration_response_resolves_exact_binding_without_cleanup() -> None:
    client = _Client()
    adapter, bindings = _adapter(client)

    def lose_response() -> None:
        bindings.after_register = None
        raise RuntimeError("synthetic lost registration response")

    bindings.after_register = lose_response
    await adapter.start()

    result = await asyncio.to_thread(adapter.setup, call_id=CALL_ID, modality="chat")

    assert result.conversation_name == client.binding.conversation_name
    assert bindings.repository.resolve_binding(CALL_ID) == client.binding
    assert client.cleanup_calls == []
    await adapter.aclose()


@pytest.mark.asyncio
async def test_registration_failure_preserves_deterministic_setup_for_exact_retry() -> None:
    client = _Client()
    adapter, bindings = _adapter(client)

    original_register = bindings.register_binding

    def fail_before_commit(**kwargs: object) -> object:
        del kwargs
        raise RuntimeError("synthetic storage outage")

    bindings.register_binding = fail_before_commit  # type: ignore[method-assign]
    await adapter.start()

    with pytest.raises(ProviderLifecycleAdapterError) as raised:
        await asyncio.to_thread(adapter.setup, call_id=CALL_ID, modality="chat")

    assert raised.value.code == "PROVIDER_BINDING_REGISTRATION_FAILED"
    assert client.cleanup_calls == []
    bindings.register_binding = original_register  # type: ignore[method-assign]
    recovered = await asyncio.to_thread(
        adapter.reconcile_setup,
        call_id=CALL_ID,
        modality="chat",
    )
    assert recovered.conversation_id == client.binding.conversation_id
    replay = await asyncio.to_thread(
        adapter.reconcile_setup,
        call_id=CALL_ID,
        modality="chat",
    )
    assert replay == recovered
    assert bindings.register_calls == 2
    await adapter.aclose()


@pytest.mark.asyncio
async def test_unreadable_registration_outcome_stays_unknown_without_destructive_cleanup() -> None:
    client = _Client()
    adapter, bindings = _adapter(client)

    def fail_registration(**kwargs: object) -> object:
        del kwargs
        raise RuntimeError("synthetic registration outage")

    def fail_lookup(application_conversation_id: str) -> ProviderBinding:
        del application_conversation_id
        raise RuntimeError("synthetic lookup outage")

    bindings.register_binding = fail_registration  # type: ignore[method-assign]
    bindings.resolve_binding = fail_lookup  # type: ignore[method-assign]
    await adapter.start()

    with pytest.raises(ProviderLifecycleAdapterError) as raised:
        await asyncio.to_thread(adapter.setup, call_id=CALL_ID, modality="chat")

    assert raised.value.code == "PROVIDER_BINDING_REGISTRATION_UNKNOWN"
    assert "synthetic" not in str(raised.value)
    assert client.cleanup_calls == []
    await adapter.aclose()


@pytest.mark.asyncio
async def test_ambiguous_provider_setup_does_not_invent_a_binding() -> None:
    client = _Client()
    client.setup_error = ProviderOutcomeUnknown()
    adapter, bindings = _adapter(client)
    await adapter.start()

    with pytest.raises(ProviderOutcomeUnknown):
        await asyncio.to_thread(adapter.setup, call_id=CALL_ID, modality="chat")

    assert bindings.register_calls == 0
    assert client.cleanup_calls == []
    client.setup_error = None
    recovered = await asyncio.to_thread(
        adapter.reconcile_setup,
        call_id=CALL_ID,
        modality="chat",
    )
    assert recovered.conversation_id == client.binding.conversation_id
    await adapter.aclose()


@pytest.mark.asyncio
async def test_bridge_timeout_is_explicitly_unknown_and_reconcile_recovers() -> None:
    client = _Client()
    client.setup_started = asyncio.Event()
    client.release_setup = asyncio.Event()
    adapter, bindings = _adapter(client)
    adapter = DialogflowProviderLifecycleAdapter(
        client=client,
        bindings=bindings,
        operation_timeout_seconds=0.02,
    )
    await adapter.start()

    with pytest.raises(ProviderLifecycleAdapterError) as raised:
        await asyncio.to_thread(adapter.setup, call_id=CALL_ID, modality="chat")

    assert raised.value.code == "PROVIDER_LIFECYCLE_OUTCOME_UNKNOWN"
    client.release_setup.set()
    recovered = await asyncio.to_thread(
        adapter.reconcile_setup,
        call_id=CALL_ID,
        modality="chat",
    )
    assert recovered.conversation_id == client.binding.conversation_id
    await adapter.aclose()


@pytest.mark.asyncio
async def test_setup_settled_before_done_callback_registration_does_not_deadlock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _Client()
    adapter, _ = _adapter(client)
    await adapter.start()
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
    outcome: concurrent.futures.Future[ProviderBindingRecord] = concurrent.futures.Future()

    def run_setup() -> None:
        try:
            outcome.set_result(adapter.setup(call_id=CALL_ID, modality="chat"))
        except Exception as error:
            outcome.set_exception(error)

    # A daemon thread, so a regression fails here instead of wedging a pool
    # thread that event-loop or interpreter shutdown would wait on.
    worker = threading.Thread(target=run_setup, daemon=True)
    worker.start()
    await asyncio.to_thread(worker.join, 5)

    assert settled_on_return == [True]
    assert not worker.is_alive(), "setup deadlocked re-acquiring the adapter state lock"
    assert outcome.result(timeout=0).conversation_id == client.binding.conversation_id
    await adapter.aclose()


@pytest.mark.asyncio
async def test_completion_requires_exact_durable_binding_and_is_idempotent() -> None:
    client = _Client()
    adapter, _ = _adapter(client)
    await adapter.start()
    binding = await asyncio.to_thread(adapter.setup, call_id=CALL_ID, modality="chat")

    await asyncio.to_thread(adapter.complete, call_id=CALL_ID, binding=binding)
    await asyncio.to_thread(adapter.complete, call_id=CALL_ID, binding=binding)

    assert client.complete_calls == [binding.conversation_name, binding.conversation_name]
    wrong = binding.model_copy(update={"conversation_id": "other-conversation"})
    with pytest.raises(ProviderLifecycleAdapterError) as raised:
        await asyncio.to_thread(adapter.complete, call_id=CALL_ID, binding=wrong)
    assert raised.value.code == "PROVIDER_BINDING_CONFLICT"
    assert len(client.complete_calls) == 2
    await adapter.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("role", "participant_suffix"),
    [("caller", "/caller-participant-0001"), ("agent", "/agent-participant-0001")],
)
async def test_message_bridge_uses_exact_bound_role_participant_on_owner_loop(
    role: str,
    participant_suffix: str,
) -> None:
    client = _Client()
    adapter, _ = _adapter(client)
    await adapter.start()
    binding = await asyncio.to_thread(adapter.setup, call_id=CALL_ID, modality="chat")
    sent_at = datetime(2026, 8, 29, 17, 30, tzinfo=UTC)

    submission = await asyncio.to_thread(
        adapter.send_human_message,
        call_id=CALL_ID,
        binding=binding,
        role=role,
        text="Bounded synthetic text.",
        request_id="request-message-0001",
        message_send_time=sent_at,
    )

    assert submission.provider_conversation_name == binding.conversation_name
    assert client.message_calls == [
        (
            next(
                participant
                for participant in (binding.caller_participant_name, binding.agent_participant_name)
                if participant.endswith(participant_suffix)
            ),
            "Bounded synthetic text.",
            "request-message-0001",
            sent_at,
        )
    ]
    assert client.running_loop is asyncio.get_running_loop()
    await adapter.aclose()


@pytest.mark.asyncio
async def test_orphan_cleanup_false_result_is_retryable() -> None:
    client = _Client()
    client.cleanup_result = False
    adapter, _ = _adapter(client)
    await adapter.start()

    with pytest.raises(ProviderLifecycleAdapterError) as raised:
        await asyncio.to_thread(adapter.cleanup_orphan, call_id=CALL_ID)

    assert raised.value.code == "PROVIDER_ORPHAN_CLEANUP_UNCERTAIN"
    client.cleanup_result = True
    await asyncio.to_thread(adapter.cleanup_orphan, call_id=CALL_ID)
    assert client.cleanup_calls == [CALL_ID, CALL_ID]
    await adapter.aclose()


@pytest.mark.asyncio
async def test_close_drains_accepted_work_and_rejects_new_calls() -> None:
    client = _Client()
    adapter, _ = _adapter(client)
    await adapter.start()
    client.setup_started = asyncio.Event()
    client.release_setup = asyncio.Event()

    setup_task = asyncio.create_task(asyncio.to_thread(adapter.setup, call_id=CALL_ID, modality="chat"))
    await client.setup_started.wait()
    close_task = asyncio.create_task(adapter.aclose())
    await asyncio.sleep(0)
    assert not close_task.done()

    with pytest.raises(ProviderLifecycleAdapterError) as closing:
        await asyncio.to_thread(adapter.cleanup_orphan, call_id=CALL_ID)
    assert closing.value.code == "PROVIDER_LIFECYCLE_NOT_RUNNING"

    client.release_setup.set()
    await setup_task
    await close_task
    assert client.closed is True

    with pytest.raises(ProviderLifecycleAdapterError) as closed:
        await asyncio.to_thread(adapter.reconcile_setup, call_id=CALL_ID, modality="chat")
    assert closed.value.code == "PROVIDER_LIFECYCLE_NOT_RUNNING"


@pytest.mark.asyncio
async def test_start_and_close_require_one_owner_loop_and_are_idempotent() -> None:
    client = _Client()
    adapter, _ = _adapter(client)
    await adapter.start()
    await adapter.start()

    def close_from_wrong_loop() -> str:
        async def invoke() -> str:
            with pytest.raises(ProviderLifecycleAdapterError) as wrong_loop:
                await adapter.aclose()
            return wrong_loop.value.code

        return asyncio.run(invoke())

    assert await asyncio.to_thread(close_from_wrong_loop) == "PROVIDER_LIFECYCLE_LOOP_MISMATCH"
    assert client.closed is False
    await adapter.aclose()
    await adapter.aclose()
    assert client.closed is True
    with pytest.raises(ProviderLifecycleAdapterError) as restart:
        await adapter.start()
    assert restart.value.code == "PROVIDER_LIFECYCLE_NOT_RUNNING"


@pytest.mark.asyncio
async def test_close_boundedly_cancels_unsettled_work_as_unknown_before_client_close() -> None:
    client = _Client()
    client.setup_started = asyncio.Event()
    client.release_setup = asyncio.Event()
    client.setup_cancelled = asyncio.Event()
    _, bindings = _adapter(client)
    adapter = DialogflowProviderLifecycleAdapter(
        client=client,
        bindings=bindings,
        operation_timeout_seconds=5,
        shutdown_timeout_seconds=0.02,
    )
    await adapter.start()
    setup_task = asyncio.create_task(asyncio.to_thread(adapter.setup, call_id=CALL_ID, modality="chat"))
    await client.setup_started.wait()

    await adapter.aclose()

    assert client.closed is True
    await client.setup_cancelled.wait()
    with pytest.raises(ProviderLifecycleAdapterError) as cancelled:
        await setup_task
    assert cancelled.value.code == "PROVIDER_LIFECYCLE_OUTCOME_UNKNOWN"


@pytest.mark.asyncio
async def test_cancelled_close_still_cancels_work_closes_client_and_becomes_terminal() -> None:
    client = _Client()
    client.setup_started = asyncio.Event()
    client.release_setup = asyncio.Event()
    client.setup_cancelled = asyncio.Event()
    adapter, _ = _adapter(client)
    await adapter.start()
    setup_task = asyncio.create_task(asyncio.to_thread(adapter.setup, call_id=CALL_ID, modality="chat"))
    await client.setup_started.wait()
    close_task = asyncio.create_task(adapter.aclose())
    await asyncio.sleep(0)

    close_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await close_task

    assert client.closed is True
    assert adapter.state == "closed"
    await client.setup_cancelled.wait()
    with pytest.raises(ProviderLifecycleAdapterError) as unknown:
        await setup_task
    assert unknown.value.code == "PROVIDER_LIFECYCLE_OUTCOME_UNKNOWN"


class _CallAuthority:
    def __init__(self) -> None:
        self.actors = {
            "caller": AuthorizedActor(
                session_id="caller-session-0001",
                role="caller",
                room_slug="main-room",
                room_generation=1,
                controller_id="caller-controller",
                controller_epoch=1,
            ),
            "agent": AuthorizedActor(
                session_id="agent-session-00001",
                role="agent",
                room_slug="main-room",
                room_generation=1,
                controller_id="agent-controller",
                controller_epoch=1,
            ),
        }

    def require_actor(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        expected_role: str,
        now: datetime,
    ) -> AuthorizedActor:
        del now
        actor = self.actors[expected_role]
        if (
            session_cookie != f"{expected_role}-cookie-secret"
            or actor.controller_id != controller_id
            or actor.controller_epoch != controller_epoch
        ):
            raise CallLifecycleError(403, "AUTHORITY_DENIED", "Call authority was denied.")
        return actor.model_copy(deep=True)

    def require_room_pair(self, actor: AuthorizedActor, *, now: datetime) -> RoomPair:
        del actor, now
        return RoomPair(
            room_slug="main-room",
            room_generation=1,
            caller_session_id=self.actors["caller"].session_id,
            agent_session_id=self.actors["agent"].session_id,
            agent_controller_id=self.actors["agent"].controller_id,
            agent_controller_epoch=self.actors["agent"].controller_epoch,
        )


class _CallPair:
    def __init__(self, authority: _CallAuthority, lifecycle_events: list[str]) -> None:
        self.authority = authority
        self.lifecycle_events = lifecycle_events

    def bind_paired_call(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> PairedBinding:
        del session_cookie, controller_id, controller_epoch
        for actor in self.authority.actors.values():
            actor.active_call_id = conversation_id
        return PairedBinding(
            conversation_id=conversation_id,
            caller_session_id=self.authority.actors["caller"].session_id,
            agent_session_id=self.authority.actors["agent"].session_id,
        )

    def unbind_paired_call(self, conversation_id: str) -> bool:
        self.lifecycle_events.append("access_cleanup")
        for actor in self.authority.actors.values():
            assert actor.active_call_id == conversation_id
            actor.active_call_id = None
        return True


@pytest.mark.asyncio
async def test_terminal_call_cleanup_completes_unregistered_setup_before_access_release() -> None:
    client = _Client()
    lifecycle_events: list[str] = []

    async def cleanup_orphan(call_id: str) -> bool:
        lifecycle_events.append("provider_cleanup")
        client.cleanup_calls.append(call_id)
        return True

    client.cleanup_orphan = cleanup_orphan  # type: ignore[method-assign]
    adapter, bindings = _adapter(client)

    def fail_registration(**kwargs: object) -> object:
        del kwargs
        raise RuntimeError("synthetic storage outage")

    bindings.register_binding = fail_registration  # type: ignore[method-assign]
    authority = _CallAuthority()
    pair = _CallPair(authority, lifecycle_events)
    service = CallLifecycleService(
        settings=CallLifecycleSettings(
            namespace="demo",
            room_slug="main-room",
            room_generation=1,
            provider_setup_attempt_seconds=5,
            cleanup_attempt_seconds=5,
        ),
        repository=CallLifecycleRepository(InMemoryDocumentBackend(), namespace="demo"),
        access_authority=authority,
        pair_binding=pair,
        pair_cleanup=pair,
        provider_lifecycle=adapter,
        identity_factory=lambda: CALL_ID,
        clock=lambda: datetime(2026, 8, 29, 15, 0, tzinfo=UTC),
    )
    await adapter.start()
    await asyncio.to_thread(
        service.set_presence,
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        target_state="available",
        idempotency_key="presence-key-0001",
    )
    offered = await asyncio.to_thread(
        service.start_call,
        "caller-cookie-secret",
        controller_id="caller-controller",
        controller_epoch=1,
        modality="chat",
        idempotency_key="start-key-000001",
    )
    with pytest.raises(CallLifecycleError) as uncertain:
        await asyncio.to_thread(
            service.accept_call,
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
            call_id=offered.call.id,
            idempotency_key="accept-key-00001",
        )
    assert uncertain.value.code == "PROVIDER_SETUP_UNCERTAIN"
    assert lifecycle_events == []

    failed = await asyncio.to_thread(
        service.fail_call,
        call_id=offered.call.id,
        failure_code="PROVIDER_SETUP_FAILED",
        idempotency_key="failure-key-0001",
    )

    assert failed.provider_cleanup.state == "complete"
    assert failed.access_cleanup.state == "complete"
    assert lifecycle_events == ["provider_cleanup", "access_cleanup"]
    await adapter.aclose()
