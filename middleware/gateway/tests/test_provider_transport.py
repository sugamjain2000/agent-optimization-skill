"""Hermetic contracts for the Agent Assist provider transport and lifecycle."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from companion_gateway.provider.dialogflow import (
    DialogflowClient,
    ProviderBinding,
    ProviderError,
    deterministic_conversation_id,
    provider_request_target,
)


class _TokenSource:
    async def token(self) -> str:
        return "synthetic-access-token"


class _FailingTokenSource:
    async def token(self) -> str:
        raise RuntimeError("synthetic credential detail")


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
) -> tuple[DialogflowClient, httpx.AsyncClient]:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = DialogflowClient(
        "tenant-project",
        "europe-west2",
        "profile-one",
        token_source=_TokenSource(),
        http_client=http,
        timeout_seconds=12.5,
    )
    return client, http


def _json(request: httpx.Request) -> dict[str, Any]:
    decoded = json.loads(request.content)
    assert isinstance(decoded, dict)
    return decoded


async def test_setup_reconciles_a_lost_create_response_with_one_deterministic_identity() -> None:
    requests: list[httpx.Request] = []
    call_id = "leave-behind-call-0001"
    conversation_id = deterministic_conversation_id(call_id)
    parent = "projects/tenant-project/locations/europe-west2"
    conversation_name = f"{parent}/conversations/{conversation_id}"
    profile = f"{parent}/conversationProfiles/profile-one"

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        path = request.url.path
        if request.method == "POST" and path.endswith("/conversations"):
            raise httpx.ReadTimeout("synthetic lost response", request=request)
        if request.method == "GET" and path.endswith(f"/conversations/{conversation_id}"):
            return httpx.Response(
                200,
                json={"name": conversation_name, "conversationProfile": profile},
            )
        if request.method == "GET" and path.endswith(f"/conversations/{conversation_id}/participants"):
            return httpx.Response(
                200,
                json={
                    "participants": [
                        {
                            "name": f"{conversation_name}/participants/human-agent",
                            "role": "HUMAN_AGENT",
                        },
                        {
                            "name": f"{conversation_name}/participants/end-user",
                            "role": "END_USER",
                        },
                    ]
                },
            )
        raise AssertionError(f"unexpected provider request: {request.method} {request.url}")

    client, http = _client(handler)
    try:
        first = await client.setup(call_id)
        second = await client.reconcile_setup(call_id)
    finally:
        await http.aclose()

    assert isinstance(first, ProviderBinding)
    assert first == second
    assert first.conversation_id == conversation_id
    assert first.conversation_name == conversation_name
    assert first.agent_participant_name.endswith("/participants/human-agent")
    assert first.caller_participant_name.endswith("/participants/end-user")
    create = requests[0]
    assert create.url.host == "europe-west2-dialogflow.googleapis.com"
    assert create.url.params["conversationId"] == conversation_id
    assert create.headers["x-goog-user-project"] == "tenant-project"
    assert create.headers["authorization"] == "Bearer synthetic-access-token"
    assert create.extensions["timeout"] == {
        "connect": 12.5,
        "read": 12.5,
        "write": 12.5,
        "pool": 12.5,
    }
    assert _json(create) == {"conversationProfile": profile}


async def test_setup_reconciles_lost_participant_create_and_rejects_duplicate_roles() -> None:
    parent = "projects/tenant-project/locations/europe-west2"
    call_id = "leave-behind-call-0002"
    conversation_id = deterministic_conversation_id(call_id)
    conversation_name = f"{parent}/conversations/{conversation_id}"
    profile = f"{parent}/conversationProfiles/profile-one"
    list_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal list_count
        if request.method == "POST" and request.url.path.endswith("/conversations"):
            return httpx.Response(
                200,
                json={"name": conversation_name, "conversationProfile": profile},
            )
        if request.method == "GET" and request.url.path.endswith("/participants"):
            list_count += 1
            if list_count == 1:
                return httpx.Response(200, json={"participants": []})
            if list_count == 2:
                return httpx.Response(
                    200,
                    json={
                        "participants": [
                            {
                                "name": f"{conversation_name}/participants/human-agent",
                                "role": "HUMAN_AGENT",
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={
                    "participants": [
                        {
                            "name": f"{conversation_name}/participants/agent-one",
                            "role": "HUMAN_AGENT",
                        },
                        {
                            "name": f"{conversation_name}/participants/agent-two",
                            "role": "HUMAN_AGENT",
                        },
                        {
                            "name": f"{conversation_name}/participants/end-user",
                            "role": "END_USER",
                        },
                    ]
                },
            )
        if request.method == "POST" and request.url.path.endswith("/participants"):
            role = _json(request)["role"]
            if role == "HUMAN_AGENT":
                raise httpx.ReadTimeout("synthetic lost response", request=request)
            assert role == "END_USER"
            return httpx.Response(
                200,
                json={
                    "name": f"{conversation_name}/participants/end-user",
                    "role": "END_USER",
                },
            )
        if request.method == "GET" and request.url.path.endswith(f"/conversations/{conversation_id}"):
            return httpx.Response(
                200,
                json={"name": conversation_name, "conversationProfile": profile},
            )
        raise AssertionError(f"unexpected provider request: {request.method} {request.url}")

    client, http = _client(handler)
    try:
        binding = await client.setup(call_id)
        assert binding.agent_participant_name.endswith("/human-agent")
        assert binding.caller_participant_name.endswith("/end-user")
        with pytest.raises(ProviderError) as captured:
            await client.reconcile_setup(call_id)
    finally:
        await http.aclose()

    assert captured.value.status == 502
    assert captured.value.code == "PROVIDER_PARTICIPANT_ROLE_CONFLICT"


async def test_reconciliation_rejects_profile_drift_without_leaking_resource_names() -> None:
    call_id = "leave-behind-call-0003"
    conversation_id = deterministic_conversation_id(call_id)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        return httpx.Response(
            200,
            json={
                "name": (f"projects/tenant-project/locations/europe-west2/conversations/{conversation_id}"),
                "conversationProfile": (
                    "projects/tenant-project/locations/europe-west2/conversationProfiles/private-profile-name"
                ),
            },
        )

    client, http = _client(handler)
    try:
        with pytest.raises(ProviderError) as captured:
            await client.reconcile_setup(call_id)
    finally:
        await http.aclose()

    assert captured.value.code == "PROVIDER_PROFILE_DRIFT"
    assert "private-profile-name" not in str(captured.value)


@pytest.mark.parametrize(
    ("project", "location", "profile"),
    [
        ("../../metadata", "us", "profile-one"),
        ("tenant-project", "US West", "profile-one"),
        ("tenant-project", "us", "profile/other"),
    ],
)
def test_constructor_rejects_unsafe_provider_configuration(project: str, location: str, profile: str) -> None:
    with pytest.raises(ProviderError) as captured:
        DialogflowClient(project, location, profile, token_source=_TokenSource())
    assert captured.value.status == 422
    assert captured.value.code == "INVALID_PROVIDER_CONFIGURATION"


async def test_constructor_accepts_opaque_leading_hyphen_profile_segment() -> None:
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(500)))
    try:
        client = DialogflowClient(
            "tenant-project",
            "us",
            "-opaque-profile-0001",
            token_source=_TokenSource(),
            http_client=http,
        )
        assert client.conversation_profile_name.endswith(
            "/conversationProfiles/-opaque-profile-0001"
        )
    finally:
        await http.aclose()


@pytest.mark.parametrize(
    "profile",
    [
        "",
        ".",
        "..",
        "profile/other",
        "profile other",
        "profile?other",
        "profile#other",
        "profile%other",
        "profile-\N{SNOWMAN}",
        "x" * 129,
    ],
)
def test_constructor_rejects_invalid_opaque_profile_segment(profile: str) -> None:
    with pytest.raises(ProviderError) as captured:
        DialogflowClient("tenant-project", "us", profile, token_source=_TokenSource())
    assert captured.value.code == "INVALID_PROVIDER_CONFIGURATION"


def test_non_profile_provider_resources_keep_strict_leading_character() -> None:
    resource = "projects/tenant-project/locations/us/conversations/-provider-conversation"

    with pytest.raises(ProviderError) as captured:
        provider_request_target(resource)

    assert captured.value.code == "INVALID_PROVIDER_CONFIGURATION"


@pytest.mark.parametrize("call_id", ["", "../other-call", "x" * 129])
def test_deterministic_identity_rejects_unbounded_or_unsafe_call_ids(call_id: str) -> None:
    with pytest.raises(ProviderError) as captured:
        deterministic_conversation_id(call_id)
    assert captured.value.code == "INVALID_PROVIDER_INPUT"


async def test_public_facade_validates_role_resource_text_and_language_bounds() -> None:
    client, http = _client(lambda request: httpx.Response(200, json={}))
    participant = (
        "projects/tenant-project/locations/europe-west2/conversations/conversation-one/"
        "participants/participant-one"
    )
    wrong_project = participant.replace("tenant-project", "other-project")
    try:
        with pytest.raises(ProviderError) as role_error:
            await client.create_participant(
                "projects/tenant-project/locations/europe-west2/conversations/conversation-one",
                "UNKNOWN_ROLE",
            )
        with pytest.raises(ProviderError) as resource_error:
            await client.analyze_content(wrong_project, "hello")
        with pytest.raises(ProviderError) as text_error:
            await client.analyze_content(participant, " " * 10)
        with pytest.raises(ProviderError) as language_error:
            await client.analyze_content(participant, "hello", "not_a_language")
    finally:
        await http.aclose()

    assert {role_error.value.code, resource_error.value.code, text_error.value.code} == {
        "INVALID_PROVIDER_INPUT"
    }
    assert language_error.value.code == "INVALID_PROVIDER_INPUT"


async def test_human_message_transport_preserves_stable_identity_time_and_exact_resource() -> None:
    participant = (
        "projects/tenant-project/locations/europe-west2/conversations/conversation-one/participants/end-user"
    )
    message_name = participant.rsplit("/participants/", 1)[0] + "/messages/message-one"
    observed: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        observed.append(request)
        return httpx.Response(200, json={"message": {"name": message_name}})

    client, http = _client(handler)
    sent_at = datetime(2026, 8, 29, 17, 30, tzinfo=UTC)
    try:
        submission = await client.send_human_message(
            participant,
            "Bounded synthetic text.",
            request_id="request-message-0001",
            message_send_time=sent_at,
        )
    finally:
        await http.aclose()

    assert submission.provider_message_name == message_name
    assert len(observed) == 1
    assert _json(observed[0]) == {
        "textInput": {"text": "Bounded synthetic text.", "languageCode": "en-US"},
        "requestId": "request-message-0001",
        "messageSendTime": sent_at.isoformat(),
    }


async def test_submit_suggestion_input_matches_the_live_proven_confirm_gate_body() -> None:
    """Request body shape matches docs/research/reactive-companion/e12_confirm_gate.py (UIM-45)."""

    participant = (
        "projects/tenant-project/locations/europe-west2/conversations/conversation-one/"
        "participants/human-agent"
    )
    answer_record = (
        "projects/tenant-project/locations/europe-west2/answerRecords/answer-record-one"
    )
    observed: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        observed.append(request)
        return httpx.Response(200, json={})

    client, http = _client(handler)
    sent_at = datetime(2026, 9, 5, 9, 15, tzinfo=UTC)
    try:
        await client.submit_suggestion_input(
            participant,
            action="CONFIRM",
            answer_record=answer_record,
            parameters={"cardType": "standard"},
            request_id="request-gate-00000001",
            message_send_time=sent_at,
        )
    finally:
        await http.aclose()

    assert len(observed) == 1
    assert observed[0].url.path.endswith(":analyzeContent")
    assert _json(observed[0]) == {
        "suggestionInput": {
            "action": "CONFIRM",
            "answerRecord": answer_record,
            "parameters": {"cardType": "standard"},
            "sendTime": sent_at.isoformat(),
        },
        "requestId": "request-gate-00000001",
        "messageSendTime": sent_at.isoformat(),
    }


async def test_submit_suggestion_input_rejects_an_action_this_provider_has_no_proof_for() -> None:
    participant = (
        "projects/tenant-project/locations/europe-west2/conversations/conversation-one/"
        "participants/human-agent"
    )
    client, http = _client(lambda request: httpx.Response(200, json={}))
    try:
        with pytest.raises(ProviderError) as error:
            await client.submit_suggestion_input(
                participant,
                action="REJECT",
                answer_record="projects/tenant-project/locations/europe-west2/answerRecords/x",
                parameters={},
                request_id="request-gate-00000002",
                message_send_time=datetime(2026, 9, 5, 9, 15, tzinfo=UTC),
            )
    finally:
        await http.aclose()
    assert error.value.status == 422


async def test_complete_is_idempotent_for_not_found_and_lost_responses() -> None:
    attempts = 0
    conversation = "projects/tenant-project/locations/europe-west2/conversations/conversation-one"

    def lost_then_missing(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ReadTimeout("synthetic lost response", request=request)
        return httpx.Response(404, json={"error": {"status": "NOT_FOUND"}})

    client, http = _client(lost_then_missing)
    try:
        assert await client.complete_conversation(conversation) == {}
        assert await client.cleanup_orphan("leave-behind-call-0004") is True
    finally:
        await http.aclose()

    assert attempts == 3


async def test_created_participant_must_belong_to_the_expected_conversation() -> None:
    parent = "projects/tenant-project/locations/europe-west2"
    call_id = "leave-behind-call-0005"
    conversation_id = deterministic_conversation_id(call_id)
    conversation_name = f"{parent}/conversations/{conversation_id}"
    profile = f"{parent}/conversationProfiles/profile-one"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/conversations"):
            return httpx.Response(
                200,
                json={"name": conversation_name, "conversationProfile": profile},
            )
        if request.method == "GET" and request.url.path.endswith("/participants"):
            return httpx.Response(200, json={"participants": []})
        if request.method == "POST" and request.url.path.endswith("/participants"):
            return httpx.Response(
                200,
                json={
                    "name": f"{parent}/conversations/other-conversation/participants/attacker",
                    "role": _json(request)["role"],
                },
            )
        raise AssertionError(f"unexpected provider request: {request.method} {request.url}")

    client, http = _client(handler)
    try:
        with pytest.raises(ProviderError) as captured:
            await client.setup(call_id)
    finally:
        await http.aclose()

    assert captured.value.code == "PROVIDER_RESOURCE_MISMATCH"


async def test_reconciliation_requires_profile_identity_and_checks_all_participant_pages() -> None:
    parent = "projects/tenant-project/locations/europe-west2"
    call_id = "leave-behind-call-0006"
    conversation_id = deterministic_conversation_id(call_id)
    conversation_name = f"{parent}/conversations/{conversation_id}"
    profile = f"{parent}/conversationProfiles/profile-one"

    def missing_profile(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"name": conversation_name})

    client, http = _client(missing_profile)
    try:
        with pytest.raises(ProviderError) as missing:
            await client.reconcile_setup(call_id)
    finally:
        await http.aclose()
    assert missing.value.code == "INVALID_PROVIDER_RESPONSE"

    def paged(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(f"/conversations/{conversation_id}"):
            return httpx.Response(
                200,
                json={"name": conversation_name, "conversationProfile": profile},
            )
        if request.url.params.get("pageToken") == "second-page":
            return httpx.Response(
                200,
                json={
                    "participants": [
                        {
                            "name": f"{conversation_name}/participants/agent-two",
                            "role": "HUMAN_AGENT",
                        },
                        {
                            "name": f"{conversation_name}/participants/end-user",
                            "role": "END_USER",
                        },
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "participants": [
                    {
                        "name": f"{conversation_name}/participants/agent-one",
                        "role": "HUMAN_AGENT",
                    }
                ],
                "nextPageToken": "second-page",
            },
        )

    client, http = _client(paged)
    try:
        with pytest.raises(ProviderError) as duplicate:
            await client.reconcile_setup(call_id)
    finally:
        await http.aclose()
    assert duplicate.value.code == "PROVIDER_PARTICIPANT_ROLE_CONFLICT"


async def test_auth_failure_is_typed_and_injected_http_lifecycle_stays_caller_owned() -> None:
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})))
    client = DialogflowClient(
        "tenant-project",
        "europe-west2",
        "profile-one",
        token_source=_FailingTokenSource(),
        http_client=http,
    )
    with pytest.raises(ProviderError) as captured:
        await client.create_conversation()
    await client.aclose()

    assert captured.value.status == 503
    assert captured.value.code == "PROVIDER_AUTHENTICATION_UNAVAILABLE"
    assert "synthetic credential detail" not in str(captured.value)
    assert captured.value.__cause__ is None
    assert http.is_closed is False
    await http.aclose()


async def test_provider_failure_is_typed_and_redacts_upstream_content() -> None:
    sentinel = "customer-content-must-not-escape"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"status": "INVALID_ARGUMENT", "message": sentinel}},
        )

    client, http = _client(handler)
    try:
        with pytest.raises(ProviderError) as captured:
            await client.create_conversation()
    finally:
        await http.aclose()

    assert captured.value.status == 400
    assert captured.value.code == "PROVIDER_INVALID_ARGUMENT"
    assert sentinel not in str(captured.value)
