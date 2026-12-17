"""Signed paired human-message mutation contract."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import httpx
import pytest
from fastapi.testclient import TestClient

from companion_gateway.access.models import SessionCreateRequest
from companion_gateway.calls.messages import PairedMessageService
from companion_gateway.calls.models import MediaReadinessRecord, ParticipantMediaReadinessRecord
from companion_gateway.config import (
    ConsoleConfig,
    FeatureConfig,
    LimitConfig,
    PairedRuntimeConfig,
    ProviderConfig,
)
from companion_gateway.kit.models import KitError, KitInquiryRequest, KitSummaryRequest
from companion_gateway.kit.service import KitOperationService
from companion_gateway.main import create_app
from companion_gateway.provider.dialogflow import (
    DialogflowClient,
    ProviderBinding,
    ProviderError,
    ProviderMessageSubmission,
    ProviderOutcomeUnknown,
    deterministic_conversation_id,
)
from companion_gateway.runtime.composition import RuntimeSecrets

PROJECT = "neutral-project"
LOCATION = "us-central1"
PROFILE_ID = "neutral-profile"
PROFILE = f"projects/{PROJECT}/locations/{LOCATION}/conversationProfiles/{PROFILE_ID}"


def _config() -> ConsoleConfig:
    return ConsoleConfig(
        provider=ProviderConfig(
            project=PROJECT,
            location=LOCATION,
            conversation_profile_id=PROFILE_ID,
        ),
        features=FeatureConfig(text=True),
        limits=LimitConfig(max_turn_chars=2000),
        paired=PairedRuntimeConfig(
            enabled=True,
            tenant_slug="demo-tenant",
            room_slug="demo-room",
            runtime_revision=1,
            room_generation=1,
            cookie_mode="loopback",
        ),
    )


def test_configured_turn_limit_rejects_before_paired_authority_mutation_or_provider_io(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )

    with TestClient(app) as client:
        call_id, caller_headers, _agent_headers = _active_call(client, app)
        accepted = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=_message(text="a" * 2000),
        )
        before_documents = app.state.runtime.document_backend.dump()
        before_provider_calls = list(provider.message_calls)
        authority_calls = 0
        publish_calls = 0

        def observe_authority(*_args: object, **_kwargs: object) -> object:
            nonlocal authority_calls
            authority_calls += 1
            raise AssertionError("over-limit text reached paired authority")

        monkeypatch.setattr(
            app.state.runtime.call_service,
            "require_assigned_participant",
            observe_authority,
        )

        def observe_publish(_record: object) -> None:
            nonlocal publish_calls
            publish_calls += 1

        monkeypatch.setattr(
            app.state.runtime.message_service.publisher,
            "publish",
            observe_publish,
        )
        rejected = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=_message(
                identity="caller-message-0002",
                text="private-sentinel-" + "b" * 1984,
                last_sequence=1,
            ),
        )

    assert accepted.status_code == 201
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "TURN_TEXT_TOO_LONG"
    assert "private-sentinel" not in rejected.text
    assert app.state.runtime.document_backend.dump() == before_documents
    assert provider.message_calls == before_provider_calls
    assert authority_calls == 0
    assert publish_calls == 0
    assert app.state.runtime.message_service._max_turn_chars == 2000
    assert app.state.runtime.kit_service._max_turn_chars == 2000


def test_paired_message_service_rejects_limit_above_model_ceiling() -> None:
    with pytest.raises(ValueError, match="turn text limit"):
        PairedMessageService(
            authority=cast(Any, object()),
            repository=cast(Any, object()),
            provider=cast(Any, object()),
            publisher=cast(Any, object()),
            max_turn_chars=4001,
        )


def test_overdue_paired_message_reconciles_before_event_mutation_or_provider_io() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )

    with TestClient(app) as client:
        call_id, caller_headers, _agent_headers = _active_call(client, app)
        calls = app.state.runtime.call_repository
        assert calls is not None
        stored = calls.get_call(call_id)
        assert stored is not None
        stored.accepted_at = datetime.now(UTC) - timedelta(seconds=1800)
        app.state.runtime.document_backend.set(
            calls.call_path(call_id),
            stored.model_dump(mode="python"),
        )
        before_provider = list(provider.message_attempts)

        rejected = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=_message(),
        )

    assert rejected.status_code == 429
    assert rejected.json()["error"]["code"] == "CALL_DURATION_EXCEEDED"
    assert provider.message_attempts == before_provider
    assert calls.get_call(call_id).failure_code == "CALL_DURATION_EXCEEDED"  # type: ignore[union-attr]


def test_overdue_paired_kit_authority_splits_terminal_truth_from_live_rejection() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )

    with TestClient(app) as client:
        call_id, _caller_headers, agent_headers = _active_call(client, app)
        calls = app.state.runtime.call_repository
        authority = app.state.runtime.kit_authority
        assert calls is not None and authority is not None
        stored = calls.get_call(call_id)
        assert stored is not None
        stored.accepted_at = datetime.now(UTC) - timedelta(seconds=1800)
        app.state.runtime.document_backend.set(
            calls.call_path(call_id),
            stored.model_dump(mode="python"),
        )
        cookie = agent_headers["Cookie"].split("=", 1)[1]

        authorized = authority.require_agent(
            cookie,
            controller_id=agent_headers["X-Pilot-Controller-ID"],
            controller_epoch=int(agent_headers["X-Pilot-Controller-Epoch"]),
            conversation_id=call_id,
        )
        with pytest.raises(KitError) as raised:
            authority.require_live_agent(
                cookie,
                controller_id=agent_headers["X-Pilot-Controller-ID"],
                controller_epoch=int(agent_headers["X-Pilot-Controller-Epoch"]),
                conversation_id=call_id,
            )

    assert authorized.state == "failed"
    assert raised.value.status_code == 429
    assert raised.value.code == "CALL_DURATION_EXCEEDED"
    assert calls.get_call(call_id).failure_code == "CALL_DURATION_EXCEEDED"  # type: ignore[union-attr]


def test_overdue_read_replay_and_gate_keep_terminal_truth_while_provider_mutations_reject() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )

    with TestClient(app) as client:
        call_id, caller_headers, agent_headers = _active_call(client, app)
        calls = app.state.runtime.call_repository
        assert calls is not None
        stored = calls.get_call(call_id)
        assert stored is not None
        stored.accepted_at = datetime.now(UTC) - timedelta(seconds=1800)
        app.state.runtime.document_backend.set(
            calls.call_path(call_id),
            stored.model_dump(mode="python"),
        )
        before_sequence = app.state.runtime.event_log_factory(call_id).latest_sequence
        before_provider = list(provider.message_attempts)

        current = client.get(f"/api/v1/calls/{call_id}", headers=caller_headers)
        replay = client.get(
            f"/api/v1/calls/{call_id}/events?afterSequence=0",
            headers=caller_headers,
        )
        gate = client.post(
            "/api/v1/kit/gate",
            headers=agent_headers,
            json={
                "conversation": call_id,
                "toolCallId": "tool-call-0001",
                "action": "CONFIRM",
            },
        )
        inquiry = client.post(
            "/api/v1/kit/inquiry",
            headers=agent_headers,
            json={
                "conversation": call_id,
                "query": "What is next?",
                "idempotencyKey": "inquiry-key-0001",
                "lastSequence": 0,
            },
        )
        summary = client.post(
            "/api/v1/kit/summary",
            headers=agent_headers,
            json={
                "conversation": call_id,
                "idempotencyKey": "summary-key-0001",
                "lastSequence": 0,
            },
        )

    assert current.status_code == 200
    assert current.json()["state"] == "failed"
    assert current.json()["failureCode"] == "CALL_DURATION_EXCEEDED"
    assert replay.status_code == 200
    # A confirmation can execute a tool, so it follows the same live-call
    # deadline as other provider mutations. Read/replay retain terminal truth.
    assert gate.status_code == 429
    assert gate.json()["error"]["code"] == "CALL_DURATION_EXCEEDED"
    for rejected in (inquiry, summary):
        assert rejected.status_code == 429
        assert rejected.json()["error"]["code"] == "CALL_DURATION_EXCEEDED"
    assert app.state.runtime.event_log_factory(call_id).latest_sequence == before_sequence
    assert provider.message_attempts == before_provider


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["inquiry", "summary"])
async def test_paired_kit_rechecks_deadline_after_waiting_for_dispatch_lock(
    operation: str,
) -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )

    with TestClient(app) as client:
        call_id, _caller_headers, agent_headers = _active_call(client, app)
        calls = app.state.runtime.call_repository
        call_service = app.state.runtime.call_service
        authority = app.state.runtime.kit_authority
        assert calls is not None and call_service is not None and authority is not None
        race_now = datetime.now(UTC)
        call_service.clock = lambda: race_now
        stored = calls.get_call(call_id)
        assert stored is not None
        stored.accepted_at = race_now - timedelta(
            seconds=call_service.settings.max_call_seconds - 1,
        )
        app.state.runtime.document_backend.set(
            calls.call_path(call_id),
            stored.model_dump(mode="python"),
        )
        reached = _ReachedKitRepository()
        first_authorization = asyncio.Event()
        blocking_calls = 0

        async def run_blocking(callback: Callable[[], object]) -> object:
            nonlocal blocking_calls
            result = callback()
            blocking_calls += 1
            if blocking_calls == 1:
                first_authorization.set()
            return result

        service = KitOperationService(
            authority=authority,
            repository=cast(Any, reached),
            correlations=cast(Any, object()),
            provider=cast(Any, _UnusedKitProvider()),
            publisher=cast(Any, object()),
            run_blocking=run_blocking,
        )
        cookie = agent_headers["Cookie"].split("=", 1)[1]
        headers = {
            "controller_id": agent_headers["X-Pilot-Controller-ID"],
            "controller_epoch": int(agent_headers["X-Pilot-Controller-Epoch"]),
        }
        request = (
            KitInquiryRequest(
                conversation=call_id,
                query="Do not dispatch after the deadline.",
                idempotency_key="paired-race-inquiry",
            )
            if operation == "inquiry"
            else KitSummaryRequest(
                conversation=call_id,
                idempotency_key="paired-race-summary",
            )
        )

        await service._dispatch_lock.acquire()
        task = asyncio.create_task(
            service.inquiry(cookie, request=request, **headers)
            if operation == "inquiry"
            else service.summary(cookie, request=request, **headers)
        )
        try:
            await asyncio.wait_for(first_authorization.wait(), timeout=1)
            stored = calls.get_call(call_id)
            assert stored is not None and stored.state == "active"
            stored.accepted_at = race_now - timedelta(
                seconds=call_service.settings.max_call_seconds,
            )
            app.state.runtime.document_backend.set(
                calls.call_path(call_id),
                stored.model_dump(mode="python"),
            )
        finally:
            service._dispatch_lock.release()

        with pytest.raises(KitError) as rejected:
            await task

    assert rejected.value.status_code == 429
    assert rejected.value.code == "CALL_DURATION_EXCEEDED"
    assert reached.calls == []
    assert provider.message_attempts == []


class _ReachedKitRepository:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def begin_inquiry(self, **_kwargs: object) -> object:
        self.calls.append("inquiry")
        raise KitError(418, "INQUIRY_REACHED", "Inquiry mutation was reached.")

    def begin_summary(self, **_kwargs: object) -> object:
        self.calls.append("summary")
        raise KitError(418, "SUMMARY_REACHED", "Summary mutation was reached.")


class _UnusedKitProvider:
    async def submit_reactive_query(self, **_kwargs: object) -> object:
        raise AssertionError("deadline race reached inquiry provider I/O")

    async def submit_summary(self, **_kwargs: object) -> object:
        raise AssertionError("deadline race reached summary provider I/O")


class _ProviderClient:
    def __init__(self) -> None:
        self.conversation_profile_name = PROFILE
        self.message_attempts: list[tuple[str, str, str, datetime]] = []
        self.message_calls: list[tuple[str, str, str, datetime]] = []
        self.message_error: Exception | None = None
        self.before_message: Callable[[], None] | None = None
        self.closed = False

    @staticmethod
    def binding(call_id: str) -> ProviderBinding:
        conversation_id = deterministic_conversation_id(call_id)
        conversation_name = f"projects/{PROJECT}/locations/{LOCATION}/conversations/{conversation_id}"
        return ProviderBinding(
            conversation_id=conversation_id,
            conversation_name=conversation_name,
            agent_participant_id="agent-participant-0001",
            agent_participant_name=f"{conversation_name}/participants/agent-participant-0001",
            caller_participant_id="caller-participant-0001",
            caller_participant_name=f"{conversation_name}/participants/caller-participant-0001",
        )

    async def setup(self, call_id: str) -> ProviderBinding:
        return self.binding(call_id)

    async def reconcile_setup(self, call_id: str) -> ProviderBinding:
        return self.binding(call_id)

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
        attempt = (participant_name, text, request_id, message_send_time)
        self.message_attempts.append(attempt)
        if self.before_message is not None:
            self.before_message()
        if self.message_error is not None:
            error = self.message_error
            if isinstance(error, ProviderOutcomeUnknown):
                self.message_error = None
            raise error
        if all(existing[2] != request_id for existing in self.message_calls):
            self.message_calls.append(attempt)
        conversation_name = participant_name.rsplit("/participants/", 1)[0]
        return ProviderMessageSubmission(
            provider_conversation_name=conversation_name,
            provider_message_name=f"{conversation_name}/messages/{request_id}",
        )

    async def reactive_query(
        self,
        participant_name: str,
        query: str,
        *,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderMessageSubmission:
        return await self.send_human_message(
            participant_name,
            query,
            request_id=request_id,
            message_send_time=message_send_time,
            language_code=language_code,
        )

    async def complete_conversation(self, conversation_name: str) -> dict[str, Any]:
        del conversation_name
        return {}

    async def cleanup_orphan(self, call_id: str) -> bool:
        del call_id
        return True

    async def aclose(self) -> None:
        self.closed = True


def _client(value: _ProviderClient) -> DialogflowClient:
    return cast(DialogflowClient, value)


def _join(app: Any, *, role: str, controller_id: str) -> str:
    service = app.state.runtime.access_service
    assert service is not None
    browser = service.prime_browser_cookie(None).cookie
    assert browser is not None
    joined = service.create_session(
        request=SessionCreateRequest.model_validate(
            {
                "tenantSlug": "demo-tenant",
                "instanceSlug": "demo-room",
                "role": role,
                "controllerId": controller_id,
            }
        ),
        browser_cookie=browser.value,
        idempotency_key=f"join-{role}-0001",
    )
    assert isinstance(joined.cookie.value, str)
    return joined.cookie.value


def _headers(app: Any, role: str, cookie: str) -> dict[str, str]:
    service = app.state.runtime.access_service
    assert service is not None
    return {
        "Cookie": f"{service.cookie_policy.session_name}={cookie}",
        "X-Pilot-Controller-ID": f"{role}-controller",
        "X-Pilot-Controller-Epoch": "1",
    }


def _active_call(
    client: TestClient,
    app: Any,
) -> tuple[str, dict[str, str], dict[str, str]]:
    caller_cookie = _join(app, role="caller", controller_id="caller-controller")
    agent_cookie = _join(app, role="agent", controller_id="agent-controller")
    caller_headers = _headers(app, "caller", caller_cookie)
    agent_headers = _headers(app, "agent", agent_cookie)
    assert (
        client.put(
            "/api/v1/agent/presence",
            headers=agent_headers,
            json={"state": "available", "idempotencyKey": "presence-key-0001"},
        ).status_code
        == 200
    )
    offered = client.post(
        "/api/v1/calls",
        headers=caller_headers,
        json={"modality": "chat", "idempotencyKey": "offer-key-000001"},
    )
    assert offered.status_code == 201
    call_id = str(offered.json()["callId"])
    accepted = client.post(
        f"/api/v1/calls/{call_id}/accept",
        headers=agent_headers,
        json={"idempotencyKey": "accept-key-00001"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["state"] == "active"
    return call_id, caller_headers, agent_headers


def _message(
    *,
    identity: str = "caller-message-0001",
    text: str = "Please check my coverage.",
    last_sequence: int = 0,
) -> dict[str, object]:
    return {
        "messageId": identity,
        "text": text,
        "idempotencyKey": f"mutation-{identity}",
        "lastSequence": last_sequence,
    }


def test_signed_roles_select_matching_participants_after_durable_human_event_commit() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )
    observed_sequences: list[int] = []

    with TestClient(app) as client:
        call_id, caller_headers, agent_headers = _active_call(client, app)

        def observe_commit() -> None:
            replay = app.state.runtime.event_log_factory(call_id).replay_page(after_sequence=0)
            observed_sequences.append(replay.latest_sequence)

        provider.before_message = observe_commit
        caller = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=_message(),
        )
        agent = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=agent_headers,
            json=_message(
                identity="agent-message-000001",
                text="I am checking that now.",
                last_sequence=1,
            ),
        )

    assert caller.status_code == 201, caller.text
    assert agent.status_code == 201, agent.text
    assert caller.json()["payload"] == {
        "type": "human_message",
        "messageId": "caller-message-0001",
        "authorRole": "end_user",
        "text": "Please check my coverage.",
    }
    assert agent.json()["payload"]["authorRole"] == "human_agent"
    assert provider.message_calls[0][0].endswith("/participants/caller-participant-0001")
    assert provider.message_calls[1][0].endswith("/participants/agent-participant-0001")
    assert observed_sequences == [1, 2]
    replay = app.state.runtime.event_log_factory(call_id).replay_page(after_sequence=0)
    assert [record.visible_to for record in replay.records] == [
        frozenset({"caller", "agent"}),
        frozenset({"caller", "agent"}),
    ]


def test_openapi_message_body_is_the_exact_role_free_contract() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )

    schema = app.openapi()["components"]["schemas"]["PairedMessageRequest"]

    assert set(schema["properties"]) == {
        "messageId",
        "text",
        "idempotencyKey",
        "lastSequence",
    }
    assert set(schema["required"]) == set(schema["properties"])
    assert schema["additionalProperties"] is False


def test_exact_retry_survives_cursor_advance_but_new_stale_mutation_is_fenced() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )
    with TestClient(app) as client:
        call_id, caller_headers, agent_headers = _active_call(client, app)
        body = _message()
        created = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=body,
        )
        advanced = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=agent_headers,
            json=_message(identity="agent-message-000001", last_sequence=1),
        )
        repeated = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=body,
        )
        stale = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=_message(identity="caller-message-0002", last_sequence=0),
        )

    assert created.status_code == 201
    assert advanced.status_code == 201
    assert repeated.status_code == 200
    assert repeated.json() == created.json()
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "EVENT_REPLAY_GAP"
    assert len(provider.message_attempts) == 2


def test_post_commit_broadcast_failure_recovers_from_replay_without_redispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )
    broadcasts = 0

    def fail_publish(_record: object) -> None:
        nonlocal broadcasts
        broadcasts += 1
        raise RuntimeError("synthetic broadcaster outage")

    monkeypatch.setattr(app.state.runtime.broadcaster, "publish", fail_publish)
    with TestClient(app) as client:
        call_id, caller_headers, _agent_headers = _active_call(client, app)
        body = _message(identity="broadcast-message-0001")
        sent = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=body,
        )
        repeated = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=body,
        )

    assert sent.status_code == 201
    assert repeated.status_code == 200
    assert repeated.json() == sent.json()
    assert broadcasts == 1
    assert len(provider.message_attempts) == 1
    replay = app.state.runtime.event_log_factory(call_id).replay_page(after_sequence=0)
    assert [record.envelope.event_id for record in replay.records] == [sent.json()["eventId"]]


def test_ambiguous_outcome_retries_the_exact_provider_identity_and_send_time() -> None:
    provider = _ProviderClient()
    provider.message_error = ProviderOutcomeUnknown()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )
    with TestClient(app) as client:
        call_id, caller_headers, _agent_headers = _active_call(client, app)
        body = _message(identity="lost-message-000001")
        lost = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=body,
        )
        recovered = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=body,
        )

    assert lost.status_code == 503
    assert lost.json()["error"]["code"] == "PROVIDER_MESSAGE_OUTCOME_UNKNOWN"
    assert recovered.status_code == 200
    assert len(provider.message_attempts) == 2
    assert {attempt[2] for attempt in provider.message_attempts} == {provider.message_attempts[0][2]}
    assert {attempt[3] for attempt in provider.message_attempts} == {provider.message_attempts[0][3]}
    replay = app.state.runtime.event_log_factory(call_id).replay_page(after_sequence=0)
    assert len(replay.records) == 1


def test_same_key_unknown_outcome_retry_is_rate_fenced_before_provider_redispatch() -> None:
    provider = _ProviderClient()
    provider.message_error = ProviderOutcomeUnknown()
    config = _config().model_copy(
        update={
            "limits": LimitConfig(
                max_turn_chars=2000,
                messages_per_minute=1,
                messages_burst_per_ten_seconds=1,
            )
        }
    )
    app = create_app(
        config,
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )
    with TestClient(app) as client:
        call_id, caller_headers, _agent_headers = _active_call(client, app)
        body = _message(identity="rate-message-000001")
        lost = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=body,
        )
        rejected = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=body,
        )

    assert lost.status_code == 503
    assert rejected.status_code == 429
    assert rejected.json()["error"]["code"] == "RATE_LIMITED"
    assert int(rejected.headers["Retry-After"]) >= 1
    assert len(provider.message_attempts) == 1
    replay = app.state.runtime.event_log_factory(call_id).replay_page(after_sequence=0)
    assert len(replay.records) == 1


def test_lost_correlation_registration_response_retries_exact_message_without_new_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )
    repository = app.state.runtime.provider_repository
    assert repository is not None
    original = repository.register_message_correlation
    lost_once = True

    def register_then_lose(**arguments: object) -> object:
        nonlocal lost_once
        result = original(**arguments)
        if lost_once:
            lost_once = False
            raise RuntimeError("synthetic lost registration response")
        return result

    monkeypatch.setattr(repository, "register_message_correlation", register_then_lose)
    with TestClient(app) as client:
        call_id, caller_headers, _agent_headers = _active_call(client, app)
        body = _message(identity="correlation-lost-0001")
        lost = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=body,
        )
        recovered = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=body,
        )

    assert lost.status_code == 503
    assert lost.json()["error"]["code"] == "PROVIDER_MESSAGE_OUTCOME_UNKNOWN"
    assert recovered.status_code == 200
    assert len(provider.message_attempts) == 2
    assert provider.message_attempts[0][2:] == provider.message_attempts[1][2:]
    replay = app.state.runtime.event_log_factory(call_id).replay_page(after_sequence=0)
    assert len(replay.records) == 1


def test_conflicting_provider_message_correlation_is_typed_and_not_reflected() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )
    repository = app.state.runtime.provider_repository
    assert repository is not None
    call_id_holder = ""

    def seed_conflict() -> None:
        _participant, _text, request_id, _send_time = provider.message_attempts[-1]
        binding = provider.binding(call_id_holder)
        repository.register_message_correlation(
            application_conversation_id=call_id_holder,
            provider_conversation_name=binding.conversation_name,
            provider_message_name=f"{binding.conversation_name}/messages/{request_id}",
            operation_id="operation-conflict-0001",
            inquiry_id="inquiry-conflict-0001",
        )

    provider.before_message = seed_conflict
    with TestClient(app) as client:
        call_id, caller_headers, _agent_headers = _active_call(client, app)
        call_id_holder = call_id
        failed = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=_message(identity="correlation-conflict-0001"),
        )

    assert failed.status_code == 502
    assert failed.json()["error"]["code"] == "PROVIDER_MESSAGE_CORRELATION_CONFLICT"
    assert "operation-conflict" not in failed.text
    replay = app.state.runtime.event_log_factory(call_id).replay_page(after_sequence=0)
    assert len(replay.records) == 1


def test_known_provider_failure_is_stable_typed_failure_not_optimistic_success() -> None:
    provider = _ProviderClient()
    provider.message_error = ProviderError(429, "PROVIDER_RATE_LIMITED")
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )
    with TestClient(app) as client:
        call_id, caller_headers, _agent_headers = _active_call(client, app)
        body = _message(identity="failed-message-0001")
        failed = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=body,
        )
        repeated = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=body,
        )

    assert failed.status_code == 503
    assert failed.json()["error"]["code"] == "PROVIDER_RATE_LIMITED"
    assert repeated.status_code == 503
    assert repeated.json()["error"]["code"] == failed.json()["error"]["code"]
    assert repeated.json()["error"]["message"] == failed.json()["error"]["message"]
    assert len(provider.message_attempts) == 1
    replay = app.state.runtime.event_log_factory(call_id).replay_page(after_sequence=0)
    assert [record.envelope.payload.type for record in replay.records] == ["human_message"]


def test_unknown_provider_failure_identity_is_redacted_from_response_and_storage() -> None:
    provider = _ProviderClient()
    sentinel = "SENTINEL_PRIVATE_PROVIDER_DETAIL"
    provider.message_error = ProviderError(400, sentinel)
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )
    with TestClient(app) as client:
        call_id, caller_headers, _agent_headers = _active_call(client, app)
        failed = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=_message(identity="redacted-message-0001"),
        )

    assert failed.status_code == 502
    assert failed.json()["error"]["code"] == "PROVIDER_MESSAGE_FAILED"
    assert sentinel not in failed.text
    backend = app.state.runtime.document_backend
    assert hasattr(backend, "dump")
    assert sentinel not in json.dumps(backend.dump(), default=str)


def test_changed_retry_and_untrusted_role_are_rejected_without_provider_io() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )
    with TestClient(app) as client:
        call_id, caller_headers, _agent_headers = _active_call(client, app)
        body = _message()
        assert (
            client.post(
                f"/api/v1/calls/{call_id}/messages",
                headers=caller_headers,
                json=body,
            ).status_code
            == 201
        )
        changed = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json={**body, "text": "Changed text."},
        )
        spoofed = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json={**_message(identity="spoofed-message-0001", last_sequence=1), "authorRole": "human_agent"},
        )
        stale_controller = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers={**caller_headers, "X-Pilot-Controller-Epoch": "2"},
            json=body,
        )

    assert changed.status_code == 409
    assert changed.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert spoofed.status_code == 422
    assert spoofed.json()["error"]["code"] == "INVALID_REQUEST"
    assert stale_controller.status_code in {403, 409}
    assert len(provider.message_attempts) == 1


def test_message_body_limit_and_validation_errors_are_no_store_and_redacted() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )
    sentinel = "PRIVATE_TRANSCRIPT_SENTINEL"
    with TestClient(app) as client:
        oversized = client.post(
            "/api/v1/calls/call-00000001/messages",
            headers={
                "Content-Type": "application/json",
                "X-Pilot-Controller-ID": "caller-controller",
                "X-Pilot-Controller-Epoch": "1",
            },
            content=b'{"messageId":"message-00000001","text":"' + b"x" * 70_000 + b'"}',
        )
        invalid = client.post(
            "/api/v1/calls/call-00000001/messages",
            headers={
                "X-Pilot-Controller-ID": "caller-controller",
                "X-Pilot-Controller-Epoch": "1",
            },
            json=_message(text=sentinel * 300),
        )

    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "CALL_REQUEST_TOO_LARGE"
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "INVALID_REQUEST"
    assert sentinel not in invalid.text
    for response in (oversized, invalid):
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["x-correlation-id"]
    assert provider.message_attempts == []


@pytest.mark.asyncio
async def test_chunked_message_body_is_bounded_before_model_allocation() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )

    async def chunks() -> AsyncIterator[bytes]:
        yield b'{"messageId":"message-00000001","text":"'
        yield b"x" * 70_000
        yield b'"}'

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:5173",
        ) as client:
            response = await client.post(
                "/api/v1/calls/call-00000001/messages",
                headers={
                    "Content-Type": "application/json",
                    "X-Pilot-Controller-ID": "caller-controller",
                    "X-Pilot-Controller-Epoch": "1",
                },
                content=chunks(),
            )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "CALL_REQUEST_TOO_LARGE"
    assert provider.message_attempts == []


def test_voice_calls_refuse_typed_turns() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=_client(provider),
    )
    with TestClient(app) as client:
        call_id, caller_headers, _agent_headers = _active_call(client, app)
        calls_repo = app.state.runtime.call_repository
        call = calls_repo.get_call(call_id)
        assert call is not None
        call.modality = "voice"
        call.media_readiness_state = "ready"
        call.media_readiness = MediaReadinessRecord(
            caller=ParticipantMediaReadinessRecord(generation=1, ready=True),
            agent=ParticipantMediaReadinessRecord(generation=1, ready=True),
        )
        app.state.runtime.document_backend.set(calls_repo.call_path(call_id), call.model_dump(mode="python"))

        response = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller_headers,
            json=_message(identity="voice-message-0001"),
        )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CALL_MODALITY_CONFLICT"
    assert response.json()["error"]["message"] == "Voice calls do not accept typed turns."
