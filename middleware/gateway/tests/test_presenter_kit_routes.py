"""Protected Companion Kit HTTP/SSE routes for standalone presenter calls."""

from __future__ import annotations

import concurrent.futures
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from companion_gateway.calls.models import (
    AuthorizedActor,
    CallLifecycleSettings,
    ProviderBindingRecord,
    RoomPair,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.config import StorageConfig
from companion_gateway.events.models import HumanMessageEventPayload
from companion_gateway.kit.authority import PresenterKitAuthority
from companion_gateway.kit.models import (
    KitError,
    KitInquiryRequest,
    KitOperationResponse,
    KitSummaryRequest,
)
from companion_gateway.kit.presenter_routes import build_presenter_kit_router
from companion_gateway.kit.provider import DialogflowKitInquiryProvider
from companion_gateway.kit.repository import FeedbackResult, KitOperationRepository
from companion_gateway.kit.service import KitOperationService
from companion_gateway.presenter.cookies import PresenterCookieCodec, PresenterCookiePolicy
from companion_gateway.presenter.models import PresenterError, PresenterSettings
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.presenter.routes import build_presenter_call_router, build_presenter_router
from companion_gateway.presenter.service import PresenterAdmissionPort, PresenterService
from companion_gateway.provider.lifecycle_adapter import DialogflowProviderLifecycleAdapter
from companion_gateway.provider_events.repository import ProviderEventRepository
from companion_gateway.runtime.composition import EventLogFactory
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.store import EventAudience

NOW = datetime(2026, 8, 29, 20, tzinfo=UTC)
ORIGIN = "http://127.0.0.1:5173"
NAMESPACE = "demo"
CALL_ID = "presenter-call-0001"
CONTROLLER = "presenter-tab-one"


class _Admission(PresenterAdmissionPort):
    allowed = True
    checks = 0

    def require_admitted(self) -> None:
        self.checks += 1
        if not self.allowed:
            raise PresenterError(
                403,
                "PRESENTER_ADMISSION_REQUIRED",
                "Presenter access is not authorized.",
            )


class _UnusedPairedAuthority:
    def require_actor(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        expected_role: str,
        now: datetime,
    ) -> AuthorizedActor:
        del session_cookie, controller_id, controller_epoch, expected_role, now
        raise AssertionError("presenter Kit must not use paired authority")

    def require_room_pair(self, actor: AuthorizedActor, *, now: datetime) -> RoomPair:
        del actor, now
        raise AssertionError("presenter Kit must not manufacture a pair")


class _UnusedPairBinding:
    def bind_paired_call(self, *args: object, **kwargs: object) -> object:
        del args, kwargs
        raise AssertionError("presenter Kit must not bind paired access")

    def unbind_paired_call(self, conversation_id: str) -> bool:
        del conversation_id
        raise AssertionError("presenter Kit must not unbind paired access")


class _ProviderLifecycle:
    def setup(self, *, call_id: str, modality: str) -> ProviderBindingRecord:
        assert modality == "chat"
        conversation = f"projects/neutral/locations/us/conversations/{call_id}"
        return ProviderBindingRecord(
            conversation_id=call_id,
            conversation_name=conversation,
            agent_participant_id="human-agent",
            agent_participant_name=f"{conversation}/participants/human-agent",
            caller_participant_id="end-user",
            caller_participant_name=f"{conversation}/participants/end-user",
        )

    def reconcile_setup(self, *, call_id: str, modality: str) -> ProviderBindingRecord:
        return self.setup(call_id=call_id, modality=modality)

    def complete(self, *, call_id: str, binding: ProviderBindingRecord) -> None:
        assert binding.conversation_id == call_id

    def cleanup_orphan(self, *, call_id: str) -> None:
        del call_id


class _KitProviderClient:
    conversation_profile_name = "projects/neutral/locations/us/conversationProfiles/profile"


@dataclass
class _Harness:
    app: FastAPI
    client: TestClient
    backend: InMemoryDocumentBackend
    presenter: PresenterService
    calls: CallLifecycleService
    event_logs: EventLogFactory
    kit_repository: KitOperationRepository
    correlations: ProviderEventRepository
    kit_provider: DialogflowKitInquiryProvider
    kit_service: KitOperationService
    admission: _Admission
    session_cookie: str

    @property
    def headers(self) -> dict[str, str]:
        return {
            "Origin": ORIGIN,
            "Sec-Fetch-Site": "same-origin",
            "X-Presenter-Controller-ID": CONTROLLER,
            "X-Presenter-Controller-Epoch": "1",
            "X-Correlation-ID": "a" * 32,
        }


def _harness() -> _Harness:
    backend = InMemoryDocumentBackend()
    admission = _Admission()
    presenter = PresenterService(
        settings=PresenterSettings(
            namespace=NAMESPACE,
            tenant_slug="gecx",
            room_slug="main-room",
            runtime_revision=3,
        ),
        repository=PresenterRepository(backend, namespace=NAMESPACE),
        cookie_codec=PresenterCookieCodec(b"presenter-kit-route-signing-000001"),
        cookie_policy=PresenterCookiePolicy(secure=False, allow_insecure_loopback=True),
        admission=admission,
        clock=lambda: NOW,
    )
    lifecycle = _ProviderLifecycle()
    provider_adapter = DialogflowProviderLifecycleAdapter(
        client=cast(Any, object()),
        bindings=cast(Any, object()),
    )
    provider_adapter.setup = lifecycle.setup  # type: ignore[method-assign]
    provider_adapter.reconcile_setup = lifecycle.reconcile_setup  # type: ignore[method-assign]
    provider_adapter.complete = lifecycle.complete  # type: ignore[method-assign]
    provider_adapter.cleanup_orphan = lifecycle.cleanup_orphan  # type: ignore[method-assign]
    calls = CallLifecycleService(
        settings=CallLifecycleSettings(
            namespace=NAMESPACE,
            room_slug="main-room",
            room_generation=1,
        ),
        repository=CallLifecycleRepository(backend, namespace=NAMESPACE),
        access_authority=cast(object, _UnusedPairedAuthority()),
        pair_binding=cast(object, _UnusedPairBinding()),
        provider_lifecycle=provider_adapter,
        presenter_repository=presenter.repository,
        identity_factory=lambda: CALL_ID,
        clock=lambda: NOW,
    )
    event_logs = EventLogFactory(
        StorageConfig(mode="memory", namespace=NAMESPACE),
        document_backend=backend,
        document_events=True,
    )
    kit_repository = KitOperationRepository(backend, namespace=NAMESPACE, clock=lambda: NOW)
    correlations = ProviderEventRepository(
        backend,
        namespace=NAMESPACE,
        project_id="neutral",
        location_id="us",
        kit_events=kit_repository,
    )
    kit_provider = DialogflowKitInquiryProvider(
        client=cast(Any, _KitProviderClient()),
        bindings=correlations,
    )
    provider_adapter._client = kit_provider._client
    provider_adapter._bindings = correlations
    kit_service = KitOperationService(
        authority=PresenterKitAuthority(presenter, calls),
        repository=kit_repository,
        correlations=correlations,
        provider=kit_provider,
        publisher=event_logs.broadcaster,
    )
    app = FastAPI()
    app.include_router(build_presenter_router(presenter, allowed_origin=ORIGIN))
    app.include_router(
        build_presenter_call_router(
            presenter,
            call_service=calls,
            allowed_origin=ORIGIN,
            allowed_modalities=frozenset({"chat"}),
        )
    )
    app.include_router(
        build_presenter_kit_router(
            presenter,
            call_service=calls,
            service=kit_service,
            event_log_factory=event_logs,
            allowed_origin=ORIGIN,
        )
    )
    client = TestClient(app, base_url=ORIGIN, raise_server_exceptions=False)
    prime_headers = {
        "Origin": ORIGIN,
        "Sec-Fetch-Site": "same-origin",
        "X-Presenter-Controller-ID": CONTROLLER,
    }
    assert client.get("/api/demo/presenter/browser", headers=prime_headers).status_code == 204
    session = client.post("/api/demo/presenter/session", headers=prime_headers)
    assert session.status_code == 201
    started = client.post(
        "/api/demo/presenter/calls",
        headers={**prime_headers, "X-Presenter-Controller-Epoch": "1"},
        json={"modality": "chat", "idempotencyKey": "start-key-0001"},
    )
    assert started.status_code == 201
    session_cookie = client.cookies.get(presenter.cookie_policy.session_name)
    assert session_cookie
    return _Harness(
        app=app,
        client=client,
        backend=backend,
        presenter=presenter,
        calls=calls,
        event_logs=event_logs,
        kit_repository=kit_repository,
        correlations=correlations,
        kit_provider=kit_provider,
        kit_service=kit_service,
        admission=admission,
        session_cookie=session_cookie,
    )


def _append(
    harness: _Harness,
    index: int,
    *,
    visible_to: frozenset[str] | None = None,
) -> None:
    harness.event_logs(CALL_ID).append(
        "message.upsert",
        HumanMessageEventPayload(
            message_id=f"message-{index:04d}",
            author_role="end_user",
            text=f"message {index}",
        ),
        visible_to=cast(frozenset[EventAudience] | None, visible_to),
    )


def test_presenter_kit_browser_contract_uses_one_base_and_presenter_authority() -> None:
    harness = _harness()
    observed: list[tuple[str, str, str, int]] = []

    async def inquiry(
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        request: KitInquiryRequest,
    ) -> KitOperationResponse:
        observed.append(("inquiry", session_cookie, controller_id, controller_epoch))
        assert request.conversation == CALL_ID
        return KitOperationResponse(operation_id="operation-0001")

    async def summary(
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        request: KitSummaryRequest,
    ) -> KitOperationResponse:
        observed.append(("summary", session_cookie, controller_id, controller_epoch))
        assert request.conversation == CALL_ID
        return KitOperationResponse(operation_id="summary-operation-0001", state="completed")

    async def feedback(
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        request: object,
    ) -> FeedbackResult:
        observed.append(("feedback", session_cookie, controller_id, controller_epoch))
        record = harness.event_logs(CALL_ID).append(
            "message.upsert",
            HumanMessageEventPayload(
                message_id="feedback-proof-message",
                author_role="end_user",
                text="feedback proof",
            ),
            visible_to=frozenset({"agent"}),
        )
        return FeedbackResult(event=record.envelope, record=record, changed=True)

    async def gate(
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        request: object,
    ) -> None:
        observed.append(("gate", session_cookie, controller_id, controller_epoch))
        raise KitError(501, "GATE_CONFIRMATION_UNSUPPORTED", "Tool confirmation is not supported.")

    harness.kit_service.inquiry = inquiry  # type: ignore[method-assign]
    harness.kit_service.summary = summary  # type: ignore[method-assign]
    harness.kit_service.feedback = feedback  # type: ignore[method-assign]
    harness.kit_service.gate = gate  # type: ignore[method-assign]

    inquiry_response = harness.client.post(
        "/api/demo/presenter/kit/inquiry",
        headers=harness.headers,
        json={
            "conversation": CALL_ID,
            "query": "What should I do next?",
            "operationId": "operation-0001",
        },
    )
    summary_response = harness.client.post(
        "/api/demo/presenter/kit/summary",
        headers=harness.headers,
        json={"conversation": CALL_ID, "idempotencyKey": "summary-key-0001"},
    )
    feedback_response = harness.client.post(
        "/api/demo/presenter/kit/feedback",
        headers=harness.headers,
        json={
            "conversation": CALL_ID,
            "suggestionId": "suggestion-0001",
            "rating": "HELPFUL",
        },
    )
    gate_response = harness.client.post(
        "/api/demo/presenter/kit/gate",
        headers=harness.headers,
        json={"conversation": CALL_ID, "toolCallId": "tool-call-0001", "action": "CONFIRM"},
    )

    assert inquiry_response.status_code == 202
    assert summary_response.status_code == 202
    assert feedback_response.status_code == 201
    assert gate_response.status_code == 501
    assert gate_response.json()["error"]["code"] == "GATE_CONFIRMATION_UNSUPPORTED"
    assert [item[0] for item in observed] == ["inquiry", "summary", "feedback", "gate"]
    assert all(item[1:] == (harness.session_cookie, CONTROLLER, 1) for item in observed)
    for response in (
        inquiry_response,
        summary_response,
        feedback_response,
        gate_response,
    ):
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Correlation-ID"] == "a" * 32

    paths = harness.app.openapi()["paths"]
    assert {path for path in paths if path.startswith("/api/demo/presenter/kit")} == {
        "/api/demo/presenter/kit/stream",
        "/api/demo/presenter/kit/inquiry",
        "/api/demo/presenter/kit/summary",
        "/api/demo/presenter/kit/feedback",
        "/api/demo/presenter/kit/gate",
        "/api/demo/presenter/kit/workflow",
    }
    stream_inputs = {
        item["name"]: item["in"]
        for item in paths["/api/demo/presenter/kit/stream"]["get"]["parameters"]
    }
    assert stream_inputs == {
        "conversationId": "query",
        "controllerId": "query",
        "controllerEpoch": "query",
        "afterSequence": "query",
    }
    mutation_inputs = {
        item["name"]: item["in"]
        for item in paths["/api/demo/presenter/kit/inquiry"]["post"]["parameters"]
    }
    assert mutation_inputs == {
        "X-Presenter-Controller-ID": "header",
        "X-Presenter-Controller-Epoch": "header",
    }


def test_presenter_kit_fails_closed_before_service_or_provider_io() -> None:
    harness = _harness()
    reached = 0

    async def inquiry(*args: object, **kwargs: object) -> KitOperationResponse:
        nonlocal reached
        del args, kwargs
        reached += 1
        return KitOperationResponse(operation_id="operation-0001")

    harness.kit_service.inquiry = inquiry  # type: ignore[method-assign]
    body = {
        "conversation": CALL_ID,
        "query": "PRIVATE_REQUEST_SENTINEL",
        "operationId": "operation-0001",
    }
    pilot_headers = {
        key: value
        for key, value in harness.headers.items()
        if not key.startswith("X-Presenter-Controller")
    }
    pilot_headers.update(
        {
            "X-Pilot-Controller-ID": CONTROLLER,
            "X-Pilot-Controller-Epoch": "1",
        }
    )
    missing_presenter_headers = harness.client.post(
        "/api/demo/presenter/kit/inquiry",
        headers=pilot_headers,
        json=body,
    )
    cross_site = harness.client.post(
        "/api/demo/presenter/kit/inquiry",
        headers={
            **harness.headers,
            "Origin": "https://attacker.example",
            "Sec-Fetch-Site": "cross-site",
        },
        json=body,
    )
    oversized = harness.client.post(
        "/api/demo/presenter/kit/inquiry",
        headers={**harness.headers, "Content-Type": "application/json"},
        content=b'{"conversation":"' + b"x" * (64 * 1024) + b'"}',
    )
    malformed = harness.client.post(
        "/api/demo/presenter/kit/inquiry",
        headers=harness.headers,
        content=b"not-json-PRIVATE_REQUEST_SENTINEL",
    )
    anonymous = TestClient(
        harness.app,
        base_url=ORIGIN,
        raise_server_exceptions=False,
    ).get(
        "/api/demo/presenter/kit/stream",
        params={
            "conversationId": CALL_ID,
            "controllerId": CONTROLLER,
            "controllerEpoch": 1,
            "afterSequence": 0,
        },
        headers={
            "Origin": ORIGIN,
            "Sec-Fetch-Site": "same-origin",
            "X-Correlation-ID": "a" * 32,
        },
    )

    assert missing_presenter_headers.status_code == 422
    assert cross_site.status_code == 403
    assert oversized.status_code == 413
    assert malformed.status_code == 422
    assert anonymous.status_code == 404
    assert anonymous.json()["error"]["code"] == "PRESENTER_SESSION_REQUIRED"
    assert reached == 0
    for response in (
        missing_presenter_headers,
        cross_site,
        oversized,
        malformed,
        anonymous,
    ):
        assert "PRIVATE_REQUEST_SENTINEL" not in response.text
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Correlation-ID"] == "a" * 32

    class _BrokenStorage:
        @property
        def mode(self) -> str:
            raise RuntimeError("PRIVATE_STREAM_SENTINEL")

    harness.event_logs._storage = cast(Any, _BrokenStorage())
    private_stream_failure = harness.client.get(
        "/api/demo/presenter/kit/stream",
        params={
            "conversationId": CALL_ID,
            "controllerId": CONTROLLER,
            "controllerEpoch": 1,
            "afterSequence": 0,
        },
        headers={
            "Origin": ORIGIN,
            "Sec-Fetch-Site": "same-origin",
            "X-Correlation-ID": "a" * 32,
        },
    )
    assert private_stream_failure.status_code == 500
    assert private_stream_failure.json()["error"]["code"] == "KIT_INTERNAL_ERROR"
    assert "PRIVATE_STREAM_SENTINEL" not in private_stream_failure.text
    assert private_stream_failure.headers["Cache-Control"] == "no-store"
    assert private_stream_failure.headers["X-Correlation-ID"] == "a" * 32


def test_presenter_kit_sse_is_agent_only_and_stops_before_post_takeover_data() -> None:
    harness = _harness()
    _append(harness, 1)
    _append(harness, 2, visible_to=frozenset({"caller"}))

    def read_stream():
        return harness.client.get(
            "/api/demo/presenter/kit/stream",
            params={
                "conversationId": CALL_ID,
                "controllerId": CONTROLLER,
                "controllerEpoch": 1,
                "afterSequence": 0,
            },
            headers={
                "Origin": ORIGIN,
                "Sec-Fetch-Site": "same-origin",
                "X-Correlation-ID": "a" * 32,
            },
        )

    checks_before_stream = harness.admission.checks
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        response_future = executor.submit(read_stream)
        deadline = time.monotonic() + 2
        while harness.event_logs.broadcaster.subscriber_count(CALL_ID) != 1:
            assert time.monotonic() < deadline
            time.sleep(0.01)

        _append(harness, 3, visible_to=frozenset({"agent"}))
        deadline = time.monotonic() + 2
        while harness.admission.checks < checks_before_stream + 5:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        harness.presenter.claim_controller(
            harness.session_cookie,
            controller_id="presenter-tab-two",
            take_over=True,
        )
        _append(harness, 4)
        response = response_future.result(timeout=2)

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Accel-Buffering"] == "no"
    assert '"sequence":1' in response.text
    assert '"sequence":2' not in response.text
    assert '"sequence":3' in response.text
    assert '"sequence":4' not in response.text


def test_presenter_kit_router_rejects_mixed_runtime_graphs() -> None:
    harness = _harness()
    paired_service = KitOperationService(
        authority=cast(Any, object()),
        repository=harness.kit_repository,
        correlations=harness.correlations,
        provider=harness.kit_provider,
        publisher=harness.event_logs.broadcaster,
    )
    with pytest.raises(ValueError, match="exact presenter Kit graph"):
        build_presenter_kit_router(
            harness.presenter,
            call_service=harness.calls,
            service=paired_service,
            event_log_factory=harness.event_logs,
            allowed_origin=ORIGIN,
        )

    other_events = EventLogFactory(
        StorageConfig(mode="memory", namespace=NAMESPACE),
        document_backend=InMemoryDocumentBackend(),
        document_events=True,
    )
    with pytest.raises(ValueError, match="exact presenter Kit graph"):
        build_presenter_kit_router(
            harness.presenter,
            call_service=harness.calls,
            service=harness.kit_service,
            event_log_factory=other_events,
            allowed_origin=ORIGIN,
        )
