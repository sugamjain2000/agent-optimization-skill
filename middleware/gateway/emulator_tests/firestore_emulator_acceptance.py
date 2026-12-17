"""Opt-in acceptance proof against a real loopback Firestore emulator.

This module intentionally does not match pytest's normal ``test_*.py``
discovery pattern. Run it only through ``make acceptance-firestore-emulator``.
"""

from __future__ import annotations

import os
import re
from asyncio import AbstractEventLoop, get_running_loop
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from fastapi.testclient import TestClient
from google.auth.credentials import AnonymousCredentials

from companion_gateway.access.models import SessionCreateRequest
from companion_gateway.config import (
    ConsoleConfig,
    FeatureConfig,
    PairedRuntimeConfig,
    ProviderConfig,
    StorageConfig,
)
from companion_gateway.events.models import HumanMessageEventPayload
from companion_gateway.main import create_app
from companion_gateway.provider.dialogflow import (
    DialogflowClient,
    ProviderBinding,
    deterministic_conversation_id,
)
from companion_gateway.runtime.composition import RuntimeSecrets, compose_runtime
from companion_gateway.runtime.documents import GoogleFirestoreDocumentBackend
from companion_gateway.runtime.firestore_events import FirestoreEventRepository
from companion_gateway.runtime.rate_limit import RateCheck, RateLimitExceeded, RatePolicy, SharedRateLimiter

_LOOPBACK_EMULATOR = re.compile(r"^127\.0\.0\.1:(?P<port>[0-9]{1,5})$")
_PROJECT = "demo-console-emulator"
_LOCATION = "us"
_PROFILE_ID = "emulator-profile"
_PROFILE = f"projects/{_PROJECT}/locations/{_LOCATION}/conversationProfiles/{_PROFILE_ID}"
_NOW = datetime(2026, 8, 30, 12, 0, tzinfo=UTC)


def _require_loopback_emulator() -> str:
    """Reject implicit/remote Firestore before any client can be constructed."""

    host = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
    match = _LOOPBACK_EMULATOR.fullmatch(host)
    if match is None or not 1024 <= int(match.group("port")) <= 65535:
        raise RuntimeError("FIRESTORE_EMULATOR_HOST must be explicit loopback 127.0.0.1:<port>")
    return host


def _client() -> Any:
    _require_loopback_emulator()
    from google.cloud import firestore

    return firestore.Client(
        project=os.environ.get("GOOGLE_CLOUD_PROJECT", _PROJECT),
        database="(default)",
        credentials=AnonymousCredentials(),
    )


def _backend(client: Any) -> GoogleFirestoreDocumentBackend:
    return GoogleFirestoreDocumentBackend(client=client)


def _event_repository(
    backend: GoogleFirestoreDocumentBackend,
    *,
    conversation_id: str = "emulator-call-0001",
) -> FirestoreEventRepository:
    return FirestoreEventRepository(
        backend,
        namespace="emulator-events",
        conversation_id=conversation_id,
        clock=lambda: _NOW,
    )


def _payload(index: int) -> HumanMessageEventPayload:
    return HumanMessageEventPayload(
        message_id=f"emulator-message-{index:04d}",
        author_role="end_user",
        text=f"emulator message {index}",
    )


def test_separate_clients_share_state_and_bounded_collection_reads() -> None:
    first_client = _client()
    second_client = _client()
    try:
        first = _backend(first_client)
        second = _backend(second_client)
        first.set("emulator/shared/items/one", {"value": 1})
        first.set("emulator/shared/items/two", {"value": 2})

        assert second.get("emulator/shared/items/one") == {"value": 1}
        assert second.list_collection("emulator/shared/items", limit=1) in (
            [{"value": 1}],
            [{"value": 2}],
        )
        assert sorted(item["value"] for item in second.list_collection("emulator/shared/items", limit=2)) == [
            1,
            2,
        ]
    finally:
        first_client.close()
        second_client.close()


def test_concurrent_real_transactions_allocate_each_event_sequence_once() -> None:
    clients = [_client() for _ in range(2)]
    repositories = [_event_repository(_backend(client)) for client in clients]

    def append(index: int) -> int:
        repository = repositories[index % len(repositories)]
        return repository.append("message.upsert", _payload(index)).sequence

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            sequences = list(executor.map(append, range(1, 3)))

        assert sorted(sequences) == [1, 2]
        page = repositories[0].replay_page(after_sequence=0, limit=2)
        assert [record.sequence for record in page.records] == [1, 2]
        assert page.replay_complete is True
    finally:
        for client in clients:
            client.close()


def test_fresh_client_restarts_and_replays_durable_events() -> None:
    first_client = _client()
    first = _event_repository(
        _backend(first_client),
        conversation_id="emulator-restart-call",
    )
    first.append("message.upsert", _payload(21))
    first_client.close()

    restarted_client = _client()
    try:
        restarted = _event_repository(
            _backend(restarted_client),
            conversation_id="emulator-restart-call",
        )
        second = restarted.append("message.upsert", _payload(22))
        replay = restarted.replay_page(after_sequence=0, limit=10)

        assert second.sequence == 2
        assert [record.envelope.payload.message_id for record in replay.records] == [
            "emulator-message-0021",
            "emulator-message-0022",
        ]
    finally:
        restarted_client.close()


def test_shared_rate_limiter_contends_at_the_exact_limit() -> None:
    clients = [_client() for _ in range(2)]
    limiters = [
        SharedRateLimiter(
            _backend(client),
            namespace="emulator-rate",
            hmac_key=b"emulator-rate-limit-key-material" * 2,
        )
        for client in clients
    ]
    policy = RatePolicy("minute", 5, timedelta(minutes=1))

    shared_subject = limiters[0].subject("actor", "shared-emulator-actor")
    for _attempt in range(4):
        limiters[0].consume(
            (RateCheck(shared_subject, "message", (policy,)),),
            now=_NOW,
        )

    def consume(index: int) -> str:
        limiter = limiters[index]
        try:
            limiter.consume(
                (
                    RateCheck(
                        shared_subject,
                        "message",
                        (policy,),
                    ),
                ),
                now=_NOW,
            )
        except RateLimitExceeded as error:
            assert error.retry_after_seconds == 60
            return error.code
        return "ACCEPTED"

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(consume, range(2)))

        assert sorted(results) == ["ACCEPTED", "RATE_LIMITED"]
    finally:
        for client in clients:
            client.close()


def test_lazy_runtime_uses_fresh_clients_and_replays_after_restart() -> None:
    clients: list[Any] = []

    def client_factory(project: str | None, database: str) -> Any:
        assert project == _PROJECT
        assert database == "(default)"
        client = _client()
        clients.append(client)
        return client

    config = ConsoleConfig(
        storage=StorageConfig(
            mode="firestore",
            namespace="emulator-runtime",
            firestore_project=_PROJECT,
        ),
    )
    first = compose_runtime(
        config,
        secrets=RuntimeSecrets(),
        firestore_client_factory=client_factory,
    )
    assert clients == []
    first_log = first.event_log_factory("emulator-runtime-call")
    first_record = first_log.append("message.upsert", _payload(31))
    assert first_record.sequence == 1
    assert len(clients) == 1
    clients[0].close()

    restarted = compose_runtime(
        config,
        secrets=RuntimeSecrets(),
        firestore_client_factory=client_factory,
    )
    assert len(clients) == 1
    restarted_log = restarted.event_log_factory("emulator-runtime-call")
    replay = restarted_log.replay_page(after_sequence=0)
    second_record = restarted_log.append("message.upsert", _payload(32))

    assert len(clients) == 2
    assert [record.sequence for record in replay.records] == [1]
    assert second_record.sequence == 2
    for client in clients[1:]:
        client.close()


class _HermeticProvider:
    """Provider lifecycle truth with no network or cloud dependency."""

    conversation_profile_name = _PROFILE

    def __init__(self) -> None:
        self.setup_calls: list[str] = []
        self.complete_calls: list[str] = []
        self.owner_loops: list[AbstractEventLoop] = []
        self.closed = False

    @staticmethod
    def _binding(call_id: str) -> ProviderBinding:
        conversation_id = deterministic_conversation_id(call_id)
        conversation_name = f"projects/{_PROJECT}/locations/{_LOCATION}/conversations/{conversation_id}"
        return ProviderBinding(
            conversation_id=conversation_id,
            conversation_name=conversation_name,
            agent_participant_id="emulator-agent-participant",
            agent_participant_name=(f"{conversation_name}/participants/emulator-agent-participant"),
            caller_participant_id="emulator-caller-participant",
            caller_participant_name=(f"{conversation_name}/participants/emulator-caller-participant"),
        )

    async def setup(self, call_id: str) -> ProviderBinding:
        self.owner_loops.append(get_running_loop())
        self.setup_calls.append(call_id)
        return self._binding(call_id)

    async def reconcile_setup(self, call_id: str) -> ProviderBinding:
        self.owner_loops.append(get_running_loop())
        return self._binding(call_id)

    async def complete_conversation(self, conversation_name: str) -> dict[str, object]:
        self.owner_loops.append(get_running_loop())
        self.complete_calls.append(conversation_name)
        return {}

    async def cleanup_orphan(self, call_id: str) -> bool:
        self.owner_loops.append(get_running_loop())
        return bool(call_id)

    async def aclose(self) -> None:
        self.owner_loops.append(get_running_loop())
        self.closed = True


def test_paired_lifecycle_survives_restart_releases_capacity_and_repeats() -> None:
    clients: list[Any] = []

    def client_factory(project: str | None, database: str) -> Any:
        assert project == _PROJECT
        assert database == "(default)"
        client = _client()
        clients.append(client)
        return client

    config = ConsoleConfig(
        provider=ProviderConfig(
            project=_PROJECT,
            location=_LOCATION,
            conversation_profile_id=_PROFILE_ID,
        ),
        features=FeatureConfig(text=True, voice=False),
        storage=StorageConfig(
            mode="firestore",
            namespace="emulator-paired-runtime",
            firestore_project=_PROJECT,
        ),
        paired=PairedRuntimeConfig(enabled=True),
    )
    secrets = RuntimeSecrets(session_signing_key=b"emulator-session-key-material-32b")
    first_provider = _HermeticProvider()
    first_app = create_app(
        config,
        runtime_secrets=secrets,
        firestore_client_factory=client_factory,
        provider_client=cast(DialogflowClient, first_provider),
    )

    with TestClient(first_app):
        first = first_app.state.runtime
        assert first.lifecycle.snapshot().state == "ready"
        assert first.access_service is not None
        assert first.call_service is not None

        caller_browser = first.access_service.prime_browser_cookie(None).cookie
        agent_browser = first.access_service.prime_browser_cookie(None).cookie
        assert caller_browser is not None
        assert agent_browser is not None
        caller = first.access_service.create_session(
            request=SessionCreateRequest(
                tenant_slug="demo-tenant",
                instance_slug="demo-room",
                role="caller",
                controller_id="emulator-caller-controller",
            ),
            browser_cookie=caller_browser.value,
            idempotency_key="join-emulator-caller-0001",
        )
        agent = first.access_service.create_session(
            request=SessionCreateRequest(
                tenant_slug="demo-tenant",
                instance_slug="demo-room",
                role="agent",
                controller_id="emulator-agent-controller",
            ),
            browser_cookie=agent_browser.value,
            idempotency_key="join-emulator-agent-00001",
        )
        first.call_service.set_presence(
            agent.cookie.value,
            controller_id="emulator-agent-controller",
            controller_epoch=1,
            target_state="available",
            idempotency_key="emulator-presence-0001",
        )
        started = first.call_service.start_call(
            caller.cookie.value,
            controller_id="emulator-caller-controller",
            controller_epoch=1,
            modality="chat",
            idempotency_key="emulator-start-call-0001",
        ).call
        accepted = first.call_service.accept_call(
            agent.cookie.value,
            controller_id="emulator-agent-controller",
            controller_epoch=1,
            call_id=started.id,
            idempotency_key="emulator-accept-call-0001",
        )

        assert accepted.state == "active"
        assert first_provider.setup_calls == [started.id]
        assert (
            first.access_service.require_controller(
                caller.cookie.value,
                controller_id="emulator-caller-controller",
                controller_epoch=1,
            ).session.active_call_id
            == started.id
        )
        assert (
            first.access_service.require_controller(
                agent.cookie.value,
                controller_id="emulator-agent-controller",
                controller_epoch=1,
            ).session.active_call_id
            == started.id
        )
        assert len(clients) == 1

    clients[0].close()
    assert first_provider.closed is True

    restarted_provider = _HermeticProvider()
    restarted_app = create_app(
        config,
        runtime_secrets=secrets,
        firestore_client_factory=client_factory,
        provider_client=cast(DialogflowClient, restarted_provider),
    )
    with TestClient(restarted_app):
        restarted = restarted_app.state.runtime
        assert restarted.lifecycle.snapshot().state == "ready"
        assert restarted.access_service is not None
        assert restarted.call_service is not None
        assert len(clients) == 2

        recovered = restarted.call_service.get_call(started.id)
        assert recovered.state == "active"
        assert restarted.call_service.reconcile() == "complete"
        assert restarted.call_service.get_call(started.id).state == "active"

        ended = restarted.call_service.end_call(
            caller.cookie.value,
            controller_id="emulator-caller-controller",
            controller_epoch=1,
            call_id=started.id,
            idempotency_key="emulator-end-call-0001",
        )
        assert ended.state == "complete"
        assert restarted.call_service.reconcile() == "complete"
        assert restarted.call_service.current_presence().state == "offline"
        assert (
            restarted.access_service.require_controller(
                caller.cookie.value,
                controller_id="emulator-caller-controller",
                controller_epoch=1,
            ).session.active_call_id
            is None
        )
        assert (
            restarted.access_service.require_controller(
                agent.cookie.value,
                controller_id="emulator-agent-controller",
                controller_epoch=1,
            ).session.active_call_id
            is None
        )

        restarted.call_service.set_presence(
            agent.cookie.value,
            controller_id="emulator-agent-controller",
            controller_epoch=1,
            target_state="available",
            idempotency_key="emulator-presence-0002",
        )
        repeated = restarted.call_service.start_call(
            caller.cookie.value,
            controller_id="emulator-caller-controller",
            controller_epoch=1,
            modality="chat",
            idempotency_key="emulator-start-call-0002",
        ).call

        assert repeated.id != started.id
        assert repeated.state == "offering"
        assert restarted_provider.complete_calls

    clients[1].close()
    assert restarted_provider.closed is True
