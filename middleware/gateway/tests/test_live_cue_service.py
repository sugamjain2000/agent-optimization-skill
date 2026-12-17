"""Tests for the Live Keyword Cue Service (cueService) and its FastAPI routes."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from companion_gateway.cues.models import CueMatchRule, UpdateCueServiceStateRequest
from companion_gateway.cues.service import LiveCueService
from companion_gateway.main import create_app
from companion_gateway.provider_events.application import ProviderEventApplication
from companion_gateway.provider_events.models import DecodedProviderEvent, InternalBidiProviderDelivery
from companion_gateway.runtime.store import EventLog, InMemoryEventRepository


def test_single_word_regex_boundary_matching() -> None:
    rule = CueMatchRule(word="walgreens")
    assert rule.matches_text("My Optum card was declined at Walgreens yesterday.")
    assert rule.matches_text("WALGREENS pharmacy")
    assert not rule.matches_text("walgreenspharmacy")
    assert not rule.matches_text("mywalgreens")


def test_single_word_validator_rejects_phrases() -> None:
    with pytest.raises(ValueError, match="single word"):
        CueMatchRule(word="declined at walgreens")


def test_live_cue_service_sequential_storyboard_and_dual_emission() -> None:
    logs: dict[str, EventLog] = {}

    def log_factory(conv_id: str) -> EventLog:
        if conv_id not in logs:
            logs[conv_id] = EventLog(conv_id, repository=InMemoryEventRepository(conv_id))
        return logs[conv_id]

    mock_notifier = MagicMock()
    mock_notifier.relay = AsyncMock()
    mock_notifier.publish_workflow_state = MagicMock()
    mock_notifier._loop = None

    service = LiveCueService(
        event_log_factory=log_factory,
        uim_notifier=mock_notifier,
        uim_binding_lookup=lambda: "projects/test-proj/locations/us/conversations/conv-123",
    )

    # Initially disabled: should not trigger
    assert service.enabled is False
    assert service.should_suppress_upstream_suggestion() is False
    triggered = service.on_transcript(
        conversation_id="conv-123",
        speaker="caller",
        text="My card declined at Walgreens.",
    )
    assert triggered == []

    # Enable cueService
    service.update_state(UpdateCueServiceStateRequest(enabled=True))
    assert service.enabled is True
    assert service.should_suppress_upstream_suggestion() is True

    # Out-of-order rule 2 ('prescription') should NOT fire before rule 1 ('walgreens')
    triggered_early = service.on_transcript(
        conversation_id="conv-123",
        speaker="caller",
        text="I need my prescription right away.",
    )
    assert triggered_early == []

    # Now speak rule 1 ('walgreens')
    triggered_step1 = service.on_transcript(
        conversation_id="conv-123",
        speaker="caller",
        text="My card declined at Walgreens.",
    )
    assert triggered_step1 == ["cue_decline_walgreens"]

    # Check emitted events on EventLog (guidance + workflow)
    events = log_factory("conv-123").replay()
    assert len(events) == 2
    assert events[0].kind == "companion.surface.upsert"
    assert events[0].payload.type == "proactive_guidance"
    # The bundle authors payloads in YAML shorthand — bare strings for
    # suggested reply/action and `sources` — which the service normalizes
    # into the canonical payload shapes rather than dropping.
    guidance = events[0].payload
    assert guidance.suggested_reply is not None
    assert "Walgreens" in guidance.suggested_reply.text
    assert guidance.suggested_action is not None
    assert "4412" in guidance.suggested_action.guideline
    assert guidance.knowledge_sources[0].title == "SOP-104: Payment Card Decline Triage"
    assert events[1].kind == "workflow.update"
    assert events[1].payload.type == "workflow_state"
    assert events[1].payload.workflow.steps[0].step_title.startswith("Verify transaction amount")
    assert not mock_notifier.publish_workflow_state.called

    # Repeat rule 1: fire_once prevents duplicate firing
    assert (
        service.on_transcript(
            conversation_id="conv-123",
            speaker="caller",
            text="Yes, Walgreens.",
        )
        == []
    )

    # Now rule 2 ('prescription') is armed and fires
    triggered_step2 = service.on_transcript(
        conversation_id="conv-123",
        speaker="caller",
        text="It was for a prescription.",
    )
    assert triggered_step2 == ["cue_policy_eligible"]
    events_after_step2 = log_factory("conv-123").replay()
    assert len(events_after_step2) == 4


@pytest.mark.asyncio
async def test_provider_event_application_mutes_upstream_suggestions_when_cue_service_on() -> None:
    log = EventLog("conv-1", repository=InMemoryEventRepository("conv-1"))
    service = LiveCueService(event_log_factory=lambda _: log)
    service.update_state(UpdateCueServiceStateRequest(enabled=True))

    observed: list[str] = []
    app_service = ProviderEventApplication(
        repository=MagicMock(),
        normalization_configuration=MagicMock(),
        publisher=MagicMock(),
        observe=lambda obs: observed.append(obs.outcome),
        cue_service=service,
    )

    suggestion_event = DecodedProviderEvent(
        kind="suggestion",
        message_id="msg-1",
        publish_time="2026-09-17T00:00:00Z",
        subscription="projects/p/subscriptions/s",
        attributes={},
        payload={"conversation": "projects/p/locations/l/conversations/c"},
    )
    await app_service.ingest(suggestion_event)
    assert observed == ["no_op"]

    bidi_suggestion = InternalBidiProviderDelivery(
        kind="suggestion",
        delivery_id="delivery-1",
        payload={},
    )
    await app_service.ingest_bidi(bidi_suggestion, application_conversation_id="conv-1")
    assert observed == ["no_op", "no_op"]


def test_cues_api_routes() -> None:
    app = create_app()
    client = TestClient(app)

    # GET /api/v1/cues/state
    res = client.get("/api/v1/cues/state")
    assert res.status_code == 200
    body = res.json()
    assert body["enabled"] is False
    assert body["activeBundleId"] == "optum-voice-pilot"
    assert len(body["availableBundles"]) >= 2

    # PUT /api/v1/cues/state -> enable and switch bundle
    res_put = client.put(
        "/api/v1/cues/state",
        json={"enabled": True, "activeBundleId": "claims-substantiation"},
    )
    assert res_put.status_code == 200
    body_put = res_put.json()
    assert body_put["enabled"] is True
    assert body_put["activeBundleId"] == "claims-substantiation"

    # POST /api/v1/cues/trigger/{rule_id}
    res_trig = client.post("/api/v1/cues/trigger/cue_claim_receipt?callId=test-call")
    assert res_trig.status_code == 200
    assert "cue_claim_receipt" in res_trig.json()["firedRuleIds"]

    # POST /api/v1/cues/reset
    res_reset = client.post("/api/v1/cues/reset?callId=test-call")
    assert res_reset.status_code == 200
    assert res_reset.json()["firedRuleIds"] == []


_BUNDLE_YAML = """\
bundle_id: "{bundle_id}"
display_name: "{bundle_id} story"
description: "Test bundle."
rules:
  - id: cue_step_one
    label: "1. Step one"
    match:
      word: alpha
      speaker: any
      fire_once: true
    emit:
      - kind: guidance.upsert
        payload:
          title: "Card"
          confidence: 0.9
"""


def _build_root_with_bundles(tmp_path: Path, bundles: dict[str, str]) -> Path:
    from shutil import copytree

    source = Path(__file__).resolve().parents[3] / "demo-build/03-build"
    build = tmp_path / "build"
    copytree(source, build)
    target = build / "live-companion" / "cue-bundles"
    target.mkdir(parents=True, exist_ok=True)
    for name, content in bundles.items():
        (target / name).write_text(content)
    return build


def test_cue_library_loads_authored_bundles_from_the_build(tmp_path, monkeypatch) -> None:
    from companion_gateway.config import ConsoleConfig, CuesConfig
    from companion_gateway.runtime.composition import compose_runtime

    build = _build_root_with_bundles(
        tmp_path,
        {
            "story.yaml": _BUNDLE_YAML.format(bundle_id="story"),
            "_draft.yaml": _BUNDLE_YAML.format(bundle_id="draft"),
        },
    )
    monkeypatch.setenv("CONSOLE_BUILD_DIR", str(build))

    runtime = compose_runtime(
        ConsoleConfig(cues=CuesConfig(library="cue-bundles", default_bundle="story"))
    )
    state = runtime.cue_service.get_state()
    assert [bundle.bundle_id for bundle in state.available_bundles] == ["story"]
    assert state.active_bundle_id == "story"


def test_cue_library_missing_directory_fails_loud(tmp_path, monkeypatch) -> None:
    import pytest

    from companion_gateway.config import ConsoleConfig, CuesConfig
    from companion_gateway.runtime.composition import RuntimeCompositionError, compose_runtime

    build = _build_root_with_bundles(tmp_path, {})
    monkeypatch.setenv("CONSOLE_BUILD_DIR", str(build))

    with pytest.raises(RuntimeCompositionError, match="does not exist"):
        compose_runtime(ConsoleConfig(cues=CuesConfig(library="no-such-bundles")))


def test_cue_default_bundle_must_exist_in_the_library(tmp_path, monkeypatch) -> None:
    import pytest

    from companion_gateway.config import ConsoleConfig, CuesConfig
    from companion_gateway.runtime.composition import RuntimeCompositionError, compose_runtime

    build = _build_root_with_bundles(
        tmp_path, {"story.yaml": _BUNDLE_YAML.format(bundle_id="story")}
    )
    monkeypatch.setenv("CONSOLE_BUILD_DIR", str(build))

    with pytest.raises(RuntimeCompositionError, match="not a loaded bundle"):
        compose_runtime(
            ConsoleConfig(cues=CuesConfig(library="cue-bundles", default_bundle="nope"))
        )


def test_cue_library_with_no_bundles_fails_loud(tmp_path, monkeypatch) -> None:
    import pytest

    from companion_gateway.config import ConsoleConfig, CuesConfig
    from companion_gateway.runtime.composition import RuntimeCompositionError, compose_runtime

    build = _build_root_with_bundles(
        tmp_path, {"_draft.yaml": _BUNDLE_YAML.format(bundle_id="draft")}
    )
    monkeypatch.setenv("CONSOLE_BUILD_DIR", str(build))

    with pytest.raises(RuntimeCompositionError, match="loads no usable bundles"):
        compose_runtime(ConsoleConfig(cues=CuesConfig(library="cue-bundles")))


def test_cartridge_ontology_metadata_teleprompter_prompts_and_reactive_cues() -> None:
    logs: dict[str, EventLog] = {}

    def log_factory(conv_id: str) -> EventLog:
        if conv_id not in logs:
            logs[conv_id] = EventLog(conv_id, repository=InMemoryEventRepository(conv_id))
        return logs[conv_id]

    service = LiveCueService(
        event_log_factory=log_factory,
        default_bundle="claims-substantiation",
    )
    service.update_state(UpdateCueServiceStateRequest(enabled=True))

    state = service.get_state("conv-claims")
    claims_summary = next(b for b in state.available_bundles if b.bundle_id == "claims-substantiation")
    assert claims_summary.recommended_mode == "cues"
    assert claims_summary.supported_modes == ["replay", "cues", "live", "synthetic"]

    # Step 1: Caller teleprompter prompt fires proactive guidance + workflow
    first_rule = state.active_rules[0]
    assert first_rule.speaker == "caller"
    assert first_rule.prompt is not None and "receipt" in first_rule.prompt
    assert service.on_transcript(
        conversation_id="conv-claims",
        speaker="caller",
        text=first_rule.prompt,
    ) == ["cue_claim_receipt"]

    # Step 2: Unscripted reactive curveball question returns [] (allowing live DF fallback)
    assert service.on_reactive_inquiry(
        conversation_id="conv-claims",
        question="What is the out-of-network orthodontic lifetime maximum?",
        operation_id="op-curveball",
    ) == []

    # Step 3: Scripted reactive inquiry matches cue and emits reactive.answer + completion
    reactive_rule = state.active_rules[1]
    assert reactive_rule.speaker == "reactive"
    assert reactive_rule.prompt is not None and "deadline" in reactive_rule.prompt
    assert service.on_reactive_inquiry(
        conversation_id="conv-claims",
        question=reactive_rule.prompt,
        operation_id="op-deadline-1",
    ) == ["cue_claim_policy_ask"]

    replayed = log_factory("conv-claims").replay()
    companion_msgs = [e for e in replayed if e.kind == "message.upsert"]
    assert len(companion_msgs) == 1
    assert companion_msgs[0].payload.operation_id == "op-deadline-1"
    assert "45 calendar days" in companion_msgs[0].payload.parts[0].text


def test_http_end_to_end_popular_modalities_chat_and_voice() -> None:
    """Exercise full FastAPI HTTP routes across popular modalities:
    1. AssistSource='cues' x Seating='single-player' x Modality='chat'
       - Teleprompter prompts in GET /api/v1/cues/state
       - Caller chat turn triggers proactive guidance + workflow cues
       - Scripted reactive inquiry returns 202 state='completed' even with COMPANION_PROVIDER=null
       - Unscripted curveball inquiry falls straight through to provider
    2. AssistSource='cues' x Seating='single-player' x Modality='voice'
       - Voice session turn triggers cues and resets cleanly
    """
    from companion_gateway.config import ConsoleConfig, CuesConfig

    app = create_app(
        ConsoleConfig(
            cues=CuesConfig(default_bundle="claims-substantiation"),
        )
    )
    client = TestClient(app)

    # Enable cue service over HTTP
    res_enable = client.put("/api/v1/cues/state", json={"enabled": True})
    assert res_enable.status_code == 200
    initial_state = res_enable.json()
    assert initial_state["enabled"] is True
    assert initial_state["activeBundleId"] == "claims-substantiation"
    claims_meta = next(b for b in initial_state["availableBundles"] if b["bundleId"] == "claims-substantiation")
    assert claims_meta["recommendedMode"] == "cues"
    assert claims_meta["supportedModes"] == ["replay", "cues", "live", "synthetic"]

    rules = initial_state["activeRules"]
    caller_rule = rules[0]
    reactive_rule = rules[1]
    assert caller_rule["speaker"] == "caller"
    assert caller_rule["prompt"] is not None
    assert reactive_rule["speaker"] == "reactive"
    assert reactive_rule["prompt"] is not None

    # --- Modality 1: AssistSource='cues' x Seating='single-player' x Modality='chat' ---
    start_chat = client.post(
        "/api/demo/conversations",
        json={"modality": "text", "idempotencyKey": "idem-start-chat"},
    )
    assert start_chat.status_code == 201
    chat_conv_id = start_chat.json()["conversationId"]

    # Caller sends teleprompter prompt via chat composer -> triggers proactive cue
    send_msg = client.post(
        f"/api/demo/conversations/{chat_conv_id}/turns",
        json={
            "messageId": "msg-caller-1",
            "authorRole": "end_user",
            "text": caller_rule["prompt"],
            "idempotencyKey": "idem-caller-turn-1",
        },
    )
    assert send_msg.status_code == 204

    cue_state_after_turn = client.get(f"/api/v1/cues/state?callId={chat_conv_id}").json()
    assert "cue_claim_receipt" in cue_state_after_turn["firedRuleIds"]

    # Operator submits scripted reactive inquiry -> answered immediately with state='completed'
    send_inq = client.post(
        f"/api/demo/conversations/{chat_conv_id}/reactive-query",
        json={
            "question": reactive_rule["prompt"],
            "operationId": "op-reactive-cues-1",
            "idempotencyKey": "idem-inq-1",
        },
    )
    assert send_inq.status_code == 202
    assert send_inq.json() == {"operationId": "op-reactive-cues-1", "state": "completed"}

    cue_state_after_inq = client.get(f"/api/v1/cues/state?callId={chat_conv_id}").json()
    assert "cue_claim_policy_ask" in cue_state_after_inq["firedRuleIds"]

    # Verify full event stream replay contains proactive guidance, workflow update, and reactive answer
    events_resp = client.get(f"/api/demo/conversations/{chat_conv_id}/events")
    assert events_resp.status_code == 200
    event_kinds = [e["kind"] for e in events_resp.json()["events"]]
    assert "companion.surface.upsert" in event_kinds
    assert "workflow.update" in event_kinds
    assert "message.upsert" in event_kinds

    # Operator submits an off-script curveball question -> falls through to provider
    send_curveball = client.post(
        f"/api/demo/conversations/{chat_conv_id}/reactive-query",
        json={
            "question": "What is the out-of-network orthodontic lifetime cap?",
            "operationId": "op-reactive-curveball",
            "idempotencyKey": "idem-inq-2",
        },
    )
    # With COMPANION_PROVIDER=null, provider fallthrough marks state='failed'
    assert send_curveball.status_code == 202
    assert send_curveball.json() == {"operationId": "op-reactive-curveball", "state": "failed"}

    # Reset conversation & cue state for Modality 2
    assert client.post("/api/demo/reset").status_code == 204

    # --- Modality 2: AssistSource='cues' x Seating='single-player' x Modality='voice' ---
    start_voice = client.post(
        "/api/demo/conversations",
        json={"modality": "voice", "idempotencyKey": "idem-start-voice"},
    )
    assert start_voice.status_code == 201
    voice_conv_id = start_voice.json()["conversationId"]

    send_voice_turn = client.post(
        f"/api/demo/conversations/{voice_conv_id}/turns",
        json={
            "messageId": "msg-voice-1",
            "authorRole": "end_user",
            "text": "I lost my pharmacy receipt for last Tuesday's prescription.",
            "idempotencyKey": "idem-voice-turn-1",
        },
    )
    assert send_voice_turn.status_code == 204
    voice_cue_state = client.get(f"/api/v1/cues/state?callId={voice_conv_id}").json()
    assert "cue_claim_receipt" in voice_cue_state["firedRuleIds"]
