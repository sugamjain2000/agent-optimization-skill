"""Explicit owner-loop bridge for the synchronous call lifecycle provider port.

FastAPI executes the call router's synchronous handlers in AnyIO worker
threads. This adapter is started on the application's event loop, then accepts
provider lifecycle calls only from threads without a running event loop. It
never creates a background loop or a per-request provider client.

Scheduling timeout or shutdown cancellation is an unknown provider outcome,
not proof that a mutation failed. The durable call lifecycle therefore keeps
the setup or cleanup action uncertain and reconciles it on the next retry.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import inspect
import re
import threading
from collections.abc import Coroutine
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal, Protocol, TypeVar

from pydantic import ValidationError

from companion_gateway.calls.models import ProviderBindingRecord
from companion_gateway.provider.dialogflow import (
    ProviderBinding,
    ProviderMessageSubmission,
    deterministic_conversation_id,
)
from companion_gateway.provider_events.repository import (
    ProviderCorrelationConflict,
    ProviderCorrelationPending,
)

if TYPE_CHECKING:
    from companion_gateway.provider.bidi_assist import BidiAssistManager

T = TypeVar("T")
LifecycleState = Literal["new", "running", "closing", "closed"]
_SUPPORTED_MODALITIES = frozenset({"chat", "voice"})
_PROVIDER_MESSAGE_TAIL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")


class AsyncProviderLifecycleClient(Protocol):
    """Minimum app-scoped async Dialogflow client contract."""

    @property
    def conversation_profile_name(self) -> str: ...

    async def setup(self, call_id: str) -> ProviderBinding: ...

    async def reconcile_setup(self, call_id: str) -> ProviderBinding: ...

    async def complete_conversation(self, conversation_name: str) -> dict[str, Any]: ...

    async def cleanup_orphan(self, call_id: str) -> bool: ...

    async def send_human_message(
        self,
        participant_name: str,
        text: str,
        *,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderMessageSubmission: ...

    async def aclose(self) -> None: ...


class ProviderBindingStore(Protocol):
    """Durable provider identity operations used by the lifecycle adapter."""

    def register_binding(
        self,
        *,
        application_conversation_id: str,
        conversation_profile_name: str,
        binding: ProviderBinding,
    ) -> object: ...

    def resolve_binding(self, application_conversation_id: str) -> ProviderBinding: ...

    def register_message_correlation(
        self,
        *,
        application_conversation_id: str,
        provider_conversation_name: str,
        provider_message_name: str,
        operation_id: str | None,
        inquiry_id: str | None,
    ) -> object: ...


class ProviderLifecycleAdapterError(RuntimeError):
    """Bounded internal failure that never includes a provider resource."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"provider lifecycle adapter error: {code}")


class DialogflowProviderLifecycleAdapter:
    """Bridge the sync call state machine to one app-owned async client.

    ``start`` and ``aclose`` belong in the FastAPI lifespan on the same owner
    loop. Accepted sync work is bounded by ``operation_timeout_seconds``.
    Close first rejects new submissions, waits up to
    ``shutdown_timeout_seconds`` for accepted work, cancels the remainder as
    outcome-unknown, and then closes the client on its owner loop.
    """

    def __init__(
        self,
        *,
        client: AsyncProviderLifecycleClient,
        bindings: ProviderBindingStore,
        operation_timeout_seconds: float = 180.0,
        shutdown_timeout_seconds: float = 15.0,
        bidi_assist: BidiAssistManager | None = None,
    ) -> None:
        if not 0 < operation_timeout_seconds <= 600:
            raise ValueError("provider lifecycle operation timeout is invalid")
        if not 0 < shutdown_timeout_seconds <= 120:
            raise ValueError("provider lifecycle shutdown timeout is invalid")
        self._client = client
        self._bindings = bindings
        self._operation_timeout_seconds = operation_timeout_seconds
        self._shutdown_timeout_seconds = shutdown_timeout_seconds
        self._bidi_assist = bidi_assist
        self._state: LifecycleState = "new"
        self._owner_loop: asyncio.AbstractEventLoop | None = None
        self._state_lock = threading.Lock()
        self._inflight: set[concurrent.futures.Future[Any]] = set()

    def bind_bidi_assist(self, bidi_assist: BidiAssistManager | None) -> None:
        self._bidi_assist = bidi_assist

    def __repr__(self) -> str:
        return f"{type(self).__name__}(state={self.state!r})"

    @property
    def state(self) -> LifecycleState:
        with self._state_lock:
            return self._state

    async def start(self) -> None:
        """Bind this single-use adapter to the current application loop."""

        loop = asyncio.get_running_loop()
        with self._state_lock:
            if self._state == "running":
                if self._owner_loop is not loop:
                    raise ProviderLifecycleAdapterError("PROVIDER_LIFECYCLE_LOOP_MISMATCH")
                return
            if self._state != "new":
                raise ProviderLifecycleAdapterError("PROVIDER_LIFECYCLE_NOT_RUNNING")
            self._owner_loop = loop
            self._state = "running"

    async def aclose(self) -> None:
        """Stop submissions, boundedly settle accepted work, and close once."""

        loop = asyncio.get_running_loop()
        with self._state_lock:
            owner_loop = self._owner_loop
            if owner_loop is not None and owner_loop is not loop:
                raise ProviderLifecycleAdapterError("PROVIDER_LIFECYCLE_LOOP_MISMATCH")
            if self._state == "closed":
                return
            if self._state == "new":
                raise ProviderLifecycleAdapterError("PROVIDER_LIFECYCLE_NOT_RUNNING")
            if self._state == "closing":
                raise ProviderLifecycleAdapterError("PROVIDER_LIFECYCLE_CLOSE_IN_PROGRESS")
            self._state = "closing"
            accepted = tuple(self._inflight)

        wrapped = tuple(asyncio.wrap_future(future) for future in accepted)
        cancellation: asyncio.CancelledError | None = None
        close_error = False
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
            for accepted_future in accepted:
                accepted_future.cancel()
            await asyncio.sleep(0)

        if self._bidi_assist is not None:
            try:
                await asyncio.wait_for(
                    self._bidi_assist.aclose(),
                    timeout=self._shutdown_timeout_seconds,
                )
            except Exception:
                close_error = True

        close_task = asyncio.create_task(self._client.aclose())
        try:
            await asyncio.wait_for(
                asyncio.shield(close_task),
                timeout=self._shutdown_timeout_seconds,
            )
        except asyncio.CancelledError as error:
            cancellation = cancellation or error
            try:
                await asyncio.wait_for(
                    asyncio.shield(close_task),
                    timeout=self._shutdown_timeout_seconds,
                )
            except Exception:
                close_task.cancel()
                close_error = True
        except Exception:
            close_task.cancel()
            close_error = True
        finally:
            with self._state_lock:
                self._state = "closed"
        if close_error:
            raise ProviderLifecycleAdapterError("PROVIDER_LIFECYCLE_CLOSE_FAILED")
        if cancellation is not None:
            raise cancellation

    def setup(self, *, call_id: str, modality: str) -> ProviderBindingRecord:
        self._require_modality(modality)
        return self._submit(self._setup(call_id))

    def reconcile_setup(
        self,
        *,
        call_id: str,
        modality: str,
    ) -> ProviderBindingRecord:
        self._require_modality(modality)
        return self._submit(self._reconcile_setup(call_id))

    def complete(self, *, call_id: str, binding: ProviderBindingRecord) -> None:
        self._submit(self._complete(call_id, binding))

    def cleanup_orphan(self, *, call_id: str) -> None:
        self._submit(self._cleanup_orphan(call_id))

    def send_human_message(
        self,
        *,
        call_id: str,
        binding: ProviderBindingRecord,
        role: str,
        text: str,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderMessageSubmission:
        """Dispatch one signed-role turn through the single owned async client."""

        return self._submit(
            self._send_human_message(
                call_id=call_id,
                binding=binding,
                role=role,
                text=text,
                request_id=request_id,
                message_send_time=message_send_time,
                language_code=language_code,
            )
        )

    async def _setup(self, call_id: str) -> ProviderBindingRecord:
        binding = await self._client.setup(call_id)
        return await self._validate_and_register(call_id, binding)

    async def _reconcile_setup(self, call_id: str) -> ProviderBindingRecord:
        binding = await self._client.reconcile_setup(call_id)
        return await self._validate_and_register(call_id, binding)

    async def _validate_and_register(
        self,
        call_id: str,
        binding: ProviderBinding,
    ) -> ProviderBindingRecord:
        try:
            record = ProviderBindingRecord.model_validate(binding, from_attributes=True)
            self._require_deterministic_binding(call_id, record)
        except (ValidationError, ProviderLifecycleAdapterError):
            cleanup_succeeded = await self._attempt_orphan_cleanup(call_id)
            if not cleanup_succeeded:
                raise ProviderLifecycleAdapterError("PROVIDER_ORPHAN_CLEANUP_UNCERTAIN") from None
            raise ProviderLifecycleAdapterError("PROVIDER_BINDING_INVALID") from None

        try:
            await asyncio.to_thread(
                self._bindings.register_binding,
                application_conversation_id=call_id,
                conversation_profile_name=self._client.conversation_profile_name,
                binding=binding,
            )
        except Exception:
            return await self._recover_registration_failure(call_id, binding, record)
        return record

    async def _recover_registration_failure(
        self,
        call_id: str,
        binding: ProviderBinding,
        record: ProviderBindingRecord,
    ) -> ProviderBindingRecord:
        try:
            resolved = await asyncio.to_thread(self._bindings.resolve_binding, call_id)
        except ProviderCorrelationPending:
            # A valid deterministic conversation remains owned by this pending
            # call and is the recovery authority for the next exact retry.
            # Completing it here would poison reconciliation with a terminal
            # provider conversation. Terminal call cleanup owns orphan removal.
            raise ProviderLifecycleAdapterError("PROVIDER_BINDING_REGISTRATION_FAILED") from None
        except ProviderCorrelationConflict:
            raise ProviderLifecycleAdapterError("PROVIDER_BINDING_CONFLICT") from None
        except Exception:
            # The store may have committed before its response was lost. Do not
            # destroy a potentially registered conversation while unreadable.
            raise ProviderLifecycleAdapterError("PROVIDER_BINDING_REGISTRATION_UNKNOWN") from None
        if resolved != binding:
            raise ProviderLifecycleAdapterError("PROVIDER_BINDING_CONFLICT")
        return record

    async def _complete(self, call_id: str, binding: ProviderBindingRecord) -> None:
        self._require_deterministic_binding(call_id, binding)
        try:
            resolved = await asyncio.to_thread(self._bindings.resolve_binding, call_id)
            resolved_record = ProviderBindingRecord.model_validate(resolved, from_attributes=True)
        except (ProviderCorrelationPending, ProviderCorrelationConflict, ValidationError):
            raise ProviderLifecycleAdapterError("PROVIDER_BINDING_CONFLICT") from None
        except Exception:
            raise ProviderLifecycleAdapterError("PROVIDER_BINDING_LOOKUP_UNKNOWN") from None
        if resolved_record != binding:
            raise ProviderLifecycleAdapterError("PROVIDER_BINDING_CONFLICT")
        if self._bidi_assist is not None:
            await self._bidi_assist.close_call(call_id)
        await self._client.complete_conversation(binding.conversation_name)

    async def _cleanup_orphan(self, call_id: str) -> None:
        try:
            deterministic_conversation_id(call_id)
        except Exception:
            raise ProviderLifecycleAdapterError("PROVIDER_LIFECYCLE_INPUT_INVALID") from None
        if self._bidi_assist is not None:
            await self._bidi_assist.close_call(call_id)
        if not await self._attempt_orphan_cleanup(call_id):
            raise ProviderLifecycleAdapterError("PROVIDER_ORPHAN_CLEANUP_UNCERTAIN")

    async def _send_human_message(
        self,
        *,
        call_id: str,
        binding: ProviderBindingRecord,
        role: str,
        text: str,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderMessageSubmission:
        self._require_deterministic_binding(call_id, binding)
        try:
            resolved = await asyncio.to_thread(self._bindings.resolve_binding, call_id)
            resolved_record = ProviderBindingRecord.model_validate(resolved, from_attributes=True)
        except (ProviderCorrelationPending, ProviderCorrelationConflict, ValidationError):
            raise ProviderLifecycleAdapterError("PROVIDER_BINDING_CONFLICT") from None
        except Exception:
            raise ProviderLifecycleAdapterError("PROVIDER_BINDING_LOOKUP_UNKNOWN") from None
        if resolved_record != binding:
            raise ProviderLifecycleAdapterError("PROVIDER_BINDING_CONFLICT")
        participant_role: Literal["caller", "agent"]
        if role == "caller":
            participant_name = binding.caller_participant_name
            participant_role = "caller"
        elif role == "agent":
            participant_name = binding.agent_participant_name
            participant_role = "agent"
        else:
            raise ProviderLifecycleAdapterError("PROVIDER_MESSAGE_ROLE_INVALID")

        submission: ProviderMessageSubmission | None = None
        if self._bidi_assist is not None and language_code == "en-US":
            submission = await self._bidi_assist.send_turn(
                call_id=call_id,
                provider_conversation_name=binding.conversation_name,
                participant_name=participant_name,
                participant_role=participant_role,
                text=text,
            )
        if submission is None:
            send_fn = self._client.send_human_message
            accepts_lang = False
            try:
                sig_params = inspect.signature(send_fn).parameters
                accepts_lang = "language_code" in sig_params or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig_params.values()
                )
            except (TypeError, ValueError):
                accepts_lang = False
            if accepts_lang and language_code != "en-US":
                submission = await send_fn(
                    participant_name,
                    text,
                    request_id=request_id,
                    message_send_time=message_send_time,
                    language_code=language_code,
                )
            else:
                submission = await send_fn(
                    participant_name,
                    text,
                    request_id=request_id,
                    message_send_time=message_send_time,
                )
        message_prefix = f"{binding.conversation_name}/messages/"
        message_tail = (
            submission.provider_message_name[len(message_prefix) :]
            if submission.provider_message_name.startswith(message_prefix)
            else ""
        )
        if (
            submission.provider_conversation_name != binding.conversation_name
            or _PROVIDER_MESSAGE_TAIL.fullmatch(message_tail) is None
        ):
            raise ProviderLifecycleAdapterError("PROVIDER_MESSAGE_RESOURCE_CONFLICT")
        try:
            await asyncio.to_thread(
                self._bindings.register_message_correlation,
                application_conversation_id=call_id,
                provider_conversation_name=submission.provider_conversation_name,
                provider_message_name=submission.provider_message_name,
                operation_id=None,
                inquiry_id=None,
            )
        except ProviderCorrelationPending:
            raise ProviderLifecycleAdapterError("PROVIDER_MESSAGE_CORRELATION_PENDING") from None
        except ProviderCorrelationConflict:
            raise ProviderLifecycleAdapterError("PROVIDER_MESSAGE_CORRELATION_CONFLICT") from None
        except ValueError:
            raise ProviderLifecycleAdapterError("PROVIDER_MESSAGE_CORRELATION_INVALID") from None
        except Exception:
            raise ProviderLifecycleAdapterError("PROVIDER_MESSAGE_CORRELATION_UNKNOWN") from None
        return submission

    async def _attempt_orphan_cleanup(self, call_id: str) -> bool:
        try:
            return await self._client.cleanup_orphan(call_id)
        except Exception:
            return False

    def _submit(self, operation: Coroutine[Any, Any, T]) -> T:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            operation.close()
            raise ProviderLifecycleAdapterError("PROVIDER_LIFECYCLE_CONTEXT_INVALID")

        with self._state_lock:
            loop = self._owner_loop
            if self._state != "running" or loop is None or not loop.is_running():
                operation.close()
                raise ProviderLifecycleAdapterError("PROVIDER_LIFECYCLE_NOT_RUNNING")
            try:
                future = asyncio.run_coroutine_threadsafe(operation, loop)
            except RuntimeError:
                operation.close()
                raise ProviderLifecycleAdapterError("PROVIDER_LIFECYCLE_NOT_RUNNING") from None
            self._inflight.add(future)
        # Register outside the lock: when the owner loop has already finished
        # the work, the callback runs inline here and takes the same lock.
        future.add_done_callback(self._discard_inflight)
        try:
            return future.result(timeout=self._operation_timeout_seconds)
        except (concurrent.futures.TimeoutError, concurrent.futures.CancelledError):
            future.cancel()
            raise ProviderLifecycleAdapterError("PROVIDER_LIFECYCLE_OUTCOME_UNKNOWN") from None

    def _discard_inflight(self, future: concurrent.futures.Future[Any]) -> None:
        with self._state_lock:
            self._inflight.discard(future)

    @staticmethod
    def _require_modality(modality: str) -> None:
        if modality not in _SUPPORTED_MODALITIES:
            raise ProviderLifecycleAdapterError("PROVIDER_LIFECYCLE_INPUT_INVALID")

    @staticmethod
    def _require_deterministic_binding(
        call_id: str,
        binding: ProviderBindingRecord,
    ) -> None:
        try:
            expected_id = deterministic_conversation_id(call_id)
        except Exception:
            raise ProviderLifecycleAdapterError("PROVIDER_LIFECYCLE_INPUT_INVALID") from None
        if binding.conversation_id != expected_id:
            raise ProviderLifecycleAdapterError("PROVIDER_BINDING_CONFLICT")


__all__ = [
    "AsyncProviderLifecycleClient",
    "DialogflowProviderLifecycleAdapter",
    "ProviderBindingStore",
    "ProviderLifecycleAdapterError",
]
