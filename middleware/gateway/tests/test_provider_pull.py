"""REQ-H4: pull ingress reuses the exact push handler with no local tunnel.

Config-shape validation, cross-field composition checks, and the transport
loop itself (decode, ack discipline, backoff, cancellation) are hermetic —
no network, no google-cloud-pubsub client.
"""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import Callable, Sequence
from typing import Any, cast

import httpx
import pytest
from pydantic import ValidationError

from companion_gateway.config import (
    ConsoleConfig,
    FeatureConfig,
    PairedRuntimeConfig,
    ProviderConfig,
    ProviderPullConfig,
)
from companion_gateway.provider.dialogflow import DialogflowClient
from companion_gateway.provider_events.models import DecodedProviderEvent, ProviderEventKind
from companion_gateway.provider_events.pull import (
    AsyncSleep,
    ProviderEventIngress,
    ProviderPullIngress,
    PullSubscriptionBinding,
)
from companion_gateway.runtime.composition import RuntimeCompositionError, RuntimeSecrets, compose_runtime

PROJECT = "demo-project"
LOCATION = "us-central1"
PROFILE_ID = "demo-profile"
PROFILE = f"projects/{PROJECT}/locations/{LOCATION}/conversationProfiles/{PROFILE_ID}"
SUGGESTIONS_SUBSCRIPTION = f"projects/{PROJECT}/subscriptions/portal-dev-suggestions-2"
LIFECYCLE_SUBSCRIPTION = f"projects/{PROJECT}/subscriptions/portal-dev-lifecycle-2"


# ----------------------------------------------------------------------------
# Config shape: `"<kind>:<subscription>"`, off when empty.
# ----------------------------------------------------------------------------


def test_empty_subscriptions_is_the_default_off_state() -> None:
    assert ProviderPullConfig().subscriptions == ()


def test_valid_entries_parse_for_both_kinds() -> None:
    config = ProviderPullConfig(
        subscriptions=(
            f"suggestion:{SUGGESTIONS_SUBSCRIPTION}",
            f"conversation:{LIFECYCLE_SUBSCRIPTION}",
        )
    )
    assert len(config.subscriptions) == 2


@pytest.mark.parametrize(
    "entry",
    [
        "projects/p/subscriptions/a",  # missing kind prefix
        "reactive:projects/p/subscriptions/a",  # unknown kind
        "suggestion:projects/p/topics/a",  # topic, not subscription
        "suggestion:subscriptions/a",  # missing project segment
        "suggestion:projects/UPPERCASE/subscriptions/a",  # invalid project id
    ],
)
def test_malformed_entries_are_rejected(entry: str) -> None:
    with pytest.raises(ValidationError):
        ProviderPullConfig(subscriptions=(entry,))


def test_duplicate_entries_are_rejected() -> None:
    entry = f"suggestion:{SUGGESTIONS_SUBSCRIPTION}"
    with pytest.raises(ValidationError):
        ProviderPullConfig(subscriptions=(entry, entry))


# ----------------------------------------------------------------------------
# Composition: fail loud, never silently fall back.
# ----------------------------------------------------------------------------


class _ProviderClient:
    def __init__(self) -> None:
        self.conversation_profile_name = PROFILE


def _client(value: _ProviderClient) -> DialogflowClient:
    return cast(DialogflowClient, value)


def _config(
    *,
    project: str = PROJECT,
    paired_enabled: bool = True,
    text_enabled: bool = True,
) -> ConsoleConfig:
    return ConsoleConfig(
        provider=ProviderConfig(project=project, location=LOCATION, conversation_profile_id=PROFILE_ID),
        features=FeatureConfig(text=text_enabled, voice=False),
        paired=PairedRuntimeConfig(enabled=paired_enabled),
    )


def _secrets(*, pull_subscriptions: tuple[str, ...] | None) -> RuntimeSecrets:
    return RuntimeSecrets(session_signing_key=b"s" * 32, provider_pull_subscriptions=pull_subscriptions)


def test_pull_subscriptions_require_a_configured_provider() -> None:
    with pytest.raises(RuntimeCompositionError, match="require a configured provider"):
        compose_runtime(
            _config(project=""),
            secrets=_secrets(pull_subscriptions=(f"suggestion:{SUGGESTIONS_SUBSCRIPTION}",)),
        )


def test_pull_subscriptions_require_the_paired_runtime() -> None:
    with pytest.raises(RuntimeCompositionError, match="require the paired runtime"):
        compose_runtime(
            _config(paired_enabled=False),
            secrets=_secrets(pull_subscriptions=(f"suggestion:{SUGGESTIONS_SUBSCRIPTION}",)),
        )


def test_pull_subscriptions_require_paired_text() -> None:
    with pytest.raises(RuntimeCompositionError, match="require paired text"):
        compose_runtime(
            _config(text_enabled=False),
            secrets=_secrets(pull_subscriptions=(f"suggestion:{SUGGESTIONS_SUBSCRIPTION}",)),
        )


def test_pull_subscription_from_a_foreign_project_is_refused() -> None:
    foreign = "suggestion:projects/some-other-project/subscriptions/portal-dev-suggestions-2"
    with pytest.raises(RuntimeCompositionError, match="different project than the provider"):
        compose_runtime(
            _config(),
            secrets=_secrets(pull_subscriptions=(foreign,)),
            provider_client_factory=lambda _configuration: _client(_ProviderClient()),
        )


def test_malformed_env_entry_fails_loud_at_composition() -> None:
    with pytest.raises(RuntimeCompositionError, match="invalid"):
        compose_runtime(
            _config(),
            secrets=_secrets(pull_subscriptions=("not-a-valid-entry",)),
            provider_client_factory=lambda _configuration: _client(_ProviderClient()),
        )


def test_composition_builds_a_ready_pull_ingress_for_every_configured_kind() -> None:
    runtime = compose_runtime(
        _config(),
        secrets=_secrets(
            pull_subscriptions=(
                f"suggestion:{SUGGESTIONS_SUBSCRIPTION}",
                f"conversation:{LIFECYCLE_SUBSCRIPTION}",
            )
        ),
        provider_client_factory=lambda _configuration: _client(_ProviderClient()),
    )
    assert runtime.provider_pull_ready is True
    ingress = runtime.provider_pull_ingress
    assert ingress is not None
    assert {binding.kind for binding in ingress._bindings} == {"conversation", "suggestion"}


def test_pull_is_off_by_default_alongside_a_fully_configured_provider() -> None:
    runtime = compose_runtime(
        _config(),
        secrets=_secrets(pull_subscriptions=None),
        provider_client_factory=lambda _configuration: _client(_ProviderClient()),
    )
    assert runtime.provider_pull_ready is False
    assert runtime.provider_pull_ingress is None


# ----------------------------------------------------------------------------
# Transport loop: decode, ack discipline, backoff, cancellation.
# ----------------------------------------------------------------------------


class _TokenSource:
    async def token(self) -> str:
        return "synthetic-access-token"


class _Ingress:
    def __init__(self, *, fail_kinds: frozenset[str] = frozenset()) -> None:
        self.events: list[DecodedProviderEvent] = []
        self._fail_kinds = fail_kinds

    async def ingest(self, event: DecodedProviderEvent) -> None:
        if event.kind in self._fail_kinds:
            raise RuntimeError("synthetic ingest failure")
        self.events.append(event)


def _binding(
    kind: ProviderEventKind, subscription: str = SUGGESTIONS_SUBSCRIPTION
) -> PullSubscriptionBinding:
    return PullSubscriptionBinding(subscription=subscription, kind=kind)


def _received(
    payload: object, *, ack_id: str = "ack-0001", message_id: str = "provider-event-0001"
) -> dict[str, Any]:
    return {
        "ackId": ack_id,
        "message": {
            "data": base64.b64encode(json.dumps(payload).encode()).decode(),
            "messageId": message_id,
            "publishTime": "2026-09-05T12:00:00Z",
            "attributes": {"source": "agent-assist"},
        },
    }


def _pull_ingress(
    ingress: ProviderEventIngress,
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    bindings: Sequence[PullSubscriptionBinding],
    sleep: AsyncSleep = asyncio.sleep,
    min_backoff_seconds: float = 1.0,
) -> ProviderPullIngress:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return ProviderPullIngress(
        bindings=bindings,
        project=PROJECT,
        ingress=ingress,
        token_source=_TokenSource(),
        http_client=http,
        sleep=sleep,
        min_backoff_seconds=min_backoff_seconds,
    )


def test_constructor_rejects_an_empty_binding_list() -> None:
    with pytest.raises(ValueError, match="at least one subscription"):
        ProviderPullIngress(bindings=(), project=PROJECT, ingress=_Ingress())


@pytest.mark.asyncio
async def test_pull_decodes_and_hands_off_the_identical_payload_push_would() -> None:
    payload = {
        "suggestionResults": [{"generateCompanionSuggestionsResponse": {"answerRecord": "answerRecords/one"}}]
    }
    ingress = _Ingress()
    acknowledged = asyncio.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(":pull"):
            assert json.loads(request.content) == {"maxMessages": 10}
            assert request.headers["Authorization"] == "Bearer synthetic-access-token"
            assert request.headers["x-goog-user-project"] == PROJECT
            if acknowledged.is_set():
                return httpx.Response(200, json={"receivedMessages": []})
            return httpx.Response(200, json={"receivedMessages": [_received(payload)]})
        if request.url.path.endswith(":acknowledge"):
            assert json.loads(request.content) == {"ackIds": ["ack-0001"]}
            acknowledged.set()
            return httpx.Response(200, json={})
        raise AssertionError(f"unexpected provider pull request: {request.method} {request.url}")

    pull = _pull_ingress(ingress, handler, bindings=[_binding("suggestion")])
    await pull.start()
    try:
        await asyncio.wait_for(acknowledged.wait(), timeout=1)
    finally:
        await pull.aclose()

    assert len(ingress.events) == 1
    event = ingress.events[0]
    assert event.kind == "suggestion"
    assert event.payload == payload
    assert event.subscription == SUGGESTIONS_SUBSCRIPTION
    assert event.message_id == "provider-event-0001"


@pytest.mark.asyncio
async def test_ingest_failure_leaves_the_message_unacked_for_redelivery() -> None:
    ingress = _Ingress(fail_kinds=frozenset({"conversation"}))
    ack_calls: list[dict[str, Any]] = []
    delivered_twice = asyncio.Event()
    pulls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal pulls
        if request.url.path.endswith(":pull"):
            pulls += 1
            if pulls == 1:
                return httpx.Response(200, json={"receivedMessages": [_received({"type": "NEW_MESSAGE"})]})
            delivered_twice.set()
            return httpx.Response(200, json={"receivedMessages": []})
        if request.url.path.endswith(":acknowledge"):
            ack_calls.append(json.loads(request.content))
            return httpx.Response(200, json={})
        raise AssertionError(f"unexpected provider pull request: {request.method} {request.url}")

    pull = _pull_ingress(ingress, handler, bindings=[_binding("conversation", LIFECYCLE_SUBSCRIPTION)])
    await pull.start()
    try:
        await asyncio.wait_for(delivered_twice.wait(), timeout=1)
    finally:
        await pull.aclose()

    assert ingress.events == []
    assert ack_calls == []


@pytest.mark.asyncio
async def test_backoff_doubles_on_http_errors_and_resets_after_recovery() -> None:
    sleeps: list[float] = []
    recovered = asyncio.Event()
    pulls = 0

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal pulls
        if request.url.path.endswith(":pull"):
            pulls += 1
            if pulls <= 2:
                return httpx.Response(500, json={"error": {"status": "INTERNAL"}})
            recovered.set()
            return httpx.Response(200, json={"receivedMessages": []})
        raise AssertionError(f"unexpected provider pull request: {request.method} {request.url}")

    pull = _pull_ingress(
        _Ingress(),
        handler,
        bindings=[_binding("suggestion")],
        sleep=fake_sleep,
        min_backoff_seconds=1.0,
    )
    await pull.start()
    try:
        await asyncio.wait_for(recovered.wait(), timeout=1)
    finally:
        await pull.aclose()

    assert sleeps == [1.0, 2.0]


@pytest.mark.asyncio
async def test_stops_cleanly_on_cancellation_even_mid_backoff() -> None:
    block = asyncio.Event()

    async def blocking_sleep(delay: float) -> None:
        del delay
        await block.wait()

    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(500, json={"error": {"status": "INTERNAL"}})

    pull = _pull_ingress(_Ingress(), handler, bindings=[_binding("suggestion")], sleep=blocking_sleep)
    await pull.start()
    await asyncio.sleep(0)
    assert pull.running is True

    await asyncio.wait_for(pull.aclose(), timeout=1)

    assert pull.running is False
    assert not any(task.get_name().startswith("provider-pull-") for task in asyncio.all_tasks())


@pytest.mark.asyncio
async def test_two_bindings_route_by_kind_and_ack_independently() -> None:
    ingress = _Ingress()
    seen_subscriptions: list[str] = []
    both_acked = asyncio.Event()
    acked_subscriptions: set[str] = set()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(":pull"):
            subscription = request.url.path.rsplit(":", 1)[0].removeprefix("/v1/")
            seen_subscriptions.append(subscription)
            if seen_subscriptions.count(subscription) == 1:
                kind = "suggestion" if subscription == SUGGESTIONS_SUBSCRIPTION else "conversation"
                payload = {"kind_marker": kind}
                return httpx.Response(200, json={"receivedMessages": [_received(payload)]})
            return httpx.Response(200, json={"receivedMessages": []})
        if request.url.path.endswith(":acknowledge"):
            subscription = request.url.path.rsplit(":", 1)[0].removeprefix("/v1/")
            acked_subscriptions.add(subscription)
            if acked_subscriptions == {SUGGESTIONS_SUBSCRIPTION, LIFECYCLE_SUBSCRIPTION}:
                both_acked.set()
            return httpx.Response(200, json={})
        raise AssertionError(f"unexpected provider pull request: {request.method} {request.url}")

    pull = _pull_ingress(
        ingress,
        handler,
        bindings=[
            _binding("suggestion", SUGGESTIONS_SUBSCRIPTION),
            _binding("conversation", LIFECYCLE_SUBSCRIPTION),
        ],
    )
    await pull.start()
    try:
        await asyncio.wait_for(both_acked.wait(), timeout=1)
    finally:
        await pull.aclose()

    kinds = {event.kind for event in ingress.events}
    assert kinds == {"suggestion", "conversation"}
