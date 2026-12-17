"""Tests for Wave 1 C2: GDC-017 full BiDi streaming assist, warm handoff, and priority control frames."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import httpx
from google.cloud import dialogflow_v2beta1

from companion_gateway.media.provider_stream import (
    AgentAssistBidiStream,
    NormalizedBidiResponse,
    normalize_bidi_response,
)
from companion_gateway.provider.bidi_assist import (
    BidiAssistManager,
    build_suggestion_input_request_from_mapping,
    build_text_config_request,
    build_text_turn_request,
    decode_varint,
    encode_varint,
    extract_intermediate_tool_calls,
    iter_length_delimited_fields,
)
from companion_gateway.provider.dialogflow import (
    MAX_SUGGESTION_INPUT_PARAMETERS,
    DialogflowClient,
    WarmHandoffContext,
    WarmHandoffTurn,
    build_warm_handoff_batch_messages,
    format_consolidated_va_transcript,
    strip_tts_inline_tags,
)


def test_protobuf_wire_helpers_text_config_suggestion_input_and_intermediate_tools() -> None:
    for sample in (0, 1, 127, 128, 300, 16384, 1_000_000):
        encoded = encode_varint(sample)
        decoded, idx = decode_varint(encoded, 0)
        assert decoded == sample
        assert idx == len(encoded)

    participant = (
        "projects/cymbal-demo/locations/us/conversations/conv-01/participants/agent-01"
    )
    cfg_req = build_text_config_request(participant)
    assert cfg_req.config.participant == participant
    raw_cfg = dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest.Config.serialize(cfg_req.config)
    field_6_chunks = list(iter_length_delimited_fields(raw_cfg, 6))
    assert field_6_chunks == [b""]

    turn_req = build_text_turn_request("Hello, how can I assist you today?")
    assert turn_req.input.turn.text == "Hello, how can I assist you today?"

    answer_record = "projects/cymbal-demo/locations/us/answerRecords/ar-confirm-01"
    si_req = build_suggestion_input_request_from_mapping(
        action="CONFIRM",
        answer_record=answer_record,
        parameters={
            "order_id": "ORD-900",
            "X-CES-Session-Id": "projects/cymbal-demo/locations/us/conversations/conv-01",
        },
        send_time=datetime(2026, 11, 9, 4, 0, tzinfo=UTC),
    )
    raw_turn = dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest.TurnInput.serialize(
        si_req.input.turn
    )
    turn_f6 = list(iter_length_delimited_fields(raw_turn, 6))
    assert len(turn_f6) == 1
    decoded_si = dialogflow_v2beta1.SuggestionInput.deserialize(turn_f6[0])
    assert decoded_si.answer_record == answer_record
    assert decoded_si.action == dialogflow_v2beta1.SuggestionInput.Action.CONFIRM

    # Build a raw BidiStreamingAnalyzeContentResponse carrying proto field 6 intermediate_tool_call_events
    tool_info = dialogflow_v2beta1.GeneratorSuggestion.ToolCallInfo(
        tool_call=dialogflow_v2beta1.ToolCall(
            tool="projects/cymbal-demo/locations/global/tools/lookup-order",
            action="lookup_order",
            answer_record=answer_record,
        )
    )
    info_bytes = dialogflow_v2beta1.GeneratorSuggestion.ToolCallInfo.serialize(tool_info)
    # ToolCallSuggestion { field 1: tool_call_info }
    suggestion_wire = b"\x0a" + encode_varint(len(info_bytes)) + info_bytes
    # ToolCallEvents { field 1: tool_call_suggestions }
    events_wire = b"\x0a" + encode_varint(len(suggestion_wire)) + suggestion_wire
    resp = dialogflow_v2beta1.BidiStreamingAnalyzeContentResponse()
    type(resp).pb(resp).MergeFromString(b"\x32" + encode_varint(len(events_wire)) + events_wire)

    extracted = extract_intermediate_tool_calls(resp)
    assert len(extracted) == 1
    assert extracted[0]["toolCall"]["action"] == "lookup_order"
    assert extracted[0]["toolCall"]["answerRecord"] == answer_record

    normalized = normalize_bidi_response(resp)
    assert normalized.suggestion_payload is not None
    ha_results = normalized.suggestion_payload["humanAgentSuggestionResults"]
    assert len(ha_results) == 1
    assert (
        ha_results[0]["generateCompanionSuggestionsResponse"]["companionSuggestion"]["toolCalls"][0][
            "toolCall"
        ]["action"]
        == "lookup_order"
    )


async def test_bidi_assist_manager_streams_turns_rotates_and_falls_back_on_unimplemented() -> None:
    ingested: list[tuple[str, str, NormalizedBidiResponse]] = []

    class _FakeBidiEvents:
        async def ingest(
            self,
            *,
            application_conversation_id: str,
            provider_conversation_name: str,
            participant_role: str,
            response: NormalizedBidiResponse,
        ) -> None:
            del provider_conversation_name
            ingested.append((application_conversation_id, participant_role, response))

    captured_requests: list[dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest] = []
    open_count = 0

    class _FakeParticipantsClient:
        async def bidi_streaming_analyze_content(self, *, requests: Any) -> Any:
            nonlocal open_count
            open_count += 1

            async def _gen() -> Any:
                turn_seq = 0
                async for req in requests:
                    captured_requests.append(req)
                    if req.config.participant:
                        continue
                    turn_seq += 1
                    msg_name = (
                        f"projects/cymbal-demo/locations/us/conversations/conv-01/messages/m-{turn_seq}"
                    )
                    yield dialogflow_v2beta1.BidiStreamingAnalyzeContentResponse(
                        analyze_content_response=dialogflow_v2beta1.AnalyzeContentResponse(
                            message=dialogflow_v2beta1.Message(
                                name=msg_name,
                                content=req.input.turn.text or "[suggestion_input]",
                            ),
                            human_agent_suggestion_results=[
                                dialogflow_v2beta1.SuggestionResult(
                                    suggest_smart_replies_response=dialogflow_v2beta1.SuggestSmartRepliesResponse()
                                )
                            ],
                        )
                    )

            return _gen()

    clock_now = 100.0
    manager = BidiAssistManager(
        bidi_events=_FakeBidiEvents(),
        client_factory=lambda _endpoint, _project: _FakeParticipantsClient(),
        monotonic=lambda: clock_now,
        rotation_seconds=270.0,
    )
    conv_name = "projects/cymbal-demo/locations/us/conversations/conv-01"
    agent_part = f"{conv_name}/participants/agent-01"

    sub = await manager.send_turn(
        call_id="call-01",
        provider_conversation_name=conv_name,
        participant_name=agent_part,
        participant_role="agent",
        text="Let me check your order right away.",
    )
    assert sub is not None
    assert sub.provider_message_name.endswith("/messages/m-1")
    assert len(sub.suggestion_results) == 1
    assert open_count == 1

    # Priority HITL suggestion_input rides the open HUMAN_AGENT BiDi stream
    sent_si = await manager.send_suggestion_input(
        call_id="call-01",
        participant_name=agent_part,
        action="CONFIRM",
        answer_record="projects/cymbal-demo/locations/us/answerRecords/ar-01",
        parameters={"order_id": "ORD-1"},
    )
    assert sent_si is True
    await asyncio.sleep(0.02)
    assert len(ingested) >= 1

    # Advance past 270s rotation threshold -> opens stream #2 cleanly
    clock_now = 400.0
    sub2 = await manager.send_turn(
        call_id="call-01",
        provider_conversation_name=conv_name,
        participant_name=agent_part,
        participant_role="agent",
        text="Your replacement order is confirmed.",
    )
    assert sub2 is not None
    assert open_count == 2
    await manager.aclose()

    # Verify automatic REST fallback when gRPC reports UNIMPLEMENTED
    class _UnimplementedError(Exception):
        def code(self) -> str:
            return "UNIMPLEMENTED"

    class _UnsupportedClient:
        async def bidi_streaming_analyze_content(self, *, requests: Any) -> Any:
            del requests
            raise _UnimplementedError("TextSessionConfig is not supported")

    fallback_mgr = BidiAssistManager(
        bidi_events=_FakeBidiEvents(),
        client_factory=lambda _e, _p: _UnsupportedClient(),
    )
    res = await fallback_mgr.send_turn(
        call_id="call-02",
        provider_conversation_name=conv_name,
        participant_name=agent_part,
        participant_role="agent",
        text="Fallback check",
    )
    assert res is None
    assert fallback_mgr.text_session_supported is False


async def test_dialogflow_warm_handoff_tts_scrubbing_and_gka_metadata() -> None:
    assert MAX_SUGGESTION_INPUT_PARAMETERS == 11
    assert strip_tts_inline_tags("[sigh] Hello [pause] I need help [short pause] please.") == (
        "Hello I need help please."
    )

    turns = [
        WarmHandoffTurn(role="USER", text="[sigh] My card was declined.", timestamp="2026-11-09T04:00:00Z"),
        WarmHandoffTurn(role="AGENT", text="[pause] Let me transfer you to a specialist."),
    ]
    consolidated = format_consolidated_va_transcript(turns, summary="Verified caller needs card assist.")
    assert "[sigh]" not in consolidated
    assert "[Virtual Agent Handoff Note]: Verified caller needs card assist." in consolidated
    assert "Customer: My card was declined." in consolidated

    conv_name = "projects/cymbal-demo/locations/us/conversations/conv-wh-01"
    caller_part = f"{conv_name}/participants/caller-01"
    va_part = f"{conv_name}/participants/va-01"
    batch_msgs = build_warm_handoff_batch_messages(
        turns,
        end_user_participant_name=caller_part,
        va_participant_name=va_part,
        consolidate=False,
        summary="Verified caller",
    )
    assert len(batch_msgs) == 3
    assert batch_msgs[1]["participantRole"] == "END_USER"
    assert batch_msgs[2]["participantRole"] == "AUTOMATED_AGENT"

    recorded_calls: list[tuple[str, str, dict[str, Any] | None]] = []

    class _StaticToken:
        async def token(self) -> str:
            return "fake-token"

    async def _df_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8")) if req.content else None
        recorded_calls.append((req.method, str(req.url), body))
        if req.url.path.endswith("/participants"):
            role = (body or {}).get("role", "HUMAN_AGENT")
            suffix = "va-auto" if role == "AUTOMATED_AGENT" else "ha-auto"
            return httpx.Response(
                200,
                json={"name": f"{conv_name}/participants/{suffix}", "role": role},
            )
        return httpx.Response(200, json={"ok": True})

    client = DialogflowClient(
        "cymbal-demo",
        "us",
        "prof-01",
        token_source=_StaticToken(),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(_df_handler)),
    )

    result = await client.seed_warm_handoff(
        conv_name,
        WarmHandoffContext(
            va_turns=turns,
            context_references={"account_tier": "gold"},
            summary="Verified caller",
        ),
        end_user_participant_name=caller_part,
        consolidate=True,
    )
    assert result["seeded_messages"] == 1
    ingest_calls = [c for c in recorded_calls if ":ingestContextReferences" in c[1]]
    assert len(ingest_calls) == 1
    ctx_refs = (ingest_calls[0][2] or {})["contextReferences"]
    assert "account_tier" in ctx_refs
    assert ctx_refs["X-CES-Session-Id"]["contextContents"][0]["content"] == conv_name


async def test_voice_bidi_stream_priority_control_queue_never_shed_by_audio() -> None:
    received_frames: list[dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest] = []
    release_reader = asyncio.Event()

    primer_ready = asyncio.Event()

    class _FakeVoiceClient:
        async def bidi_streaming_analyze_content(self, *, requests: Any) -> Any:
            async def _gen() -> Any:
                it = requests.__aiter__()
                # Consume config (1) + silence primer (2)
                received_frames.append(await it.__anext__())
                received_frames.append(await it.__anext__())
                # Start advancing past primer so _primer_consumed.set() fires immediately
                next_task = asyncio.create_task(it.__anext__())
                primer_ready.set()
                await release_reader.wait()
                try:
                    first_after = await next_task
                    received_frames.append(first_after)
                    async for req in it:
                        received_frames.append(req)
                except StopAsyncIteration:
                    pass
                if False:
                    yield None

            return _gen()

    participant = "projects/cymbal-demo/locations/us/conversations/conv-v1/participants/agent-v1"
    stream = AgentAssistBidiStream(
        participant_name=participant,
        on_response=lambda _r: asyncio.sleep(0),
        client_factory=lambda _e, _p: _FakeVoiceClient(),
    )
    await stream.start()
    await primer_ready.wait()

    # Enqueue priority suggestion_input AND flood audio frames to trigger shedding
    ok = await stream.send_suggestion_input(
        action="CONFIRM",
        answer_record="projects/cymbal-demo/locations/us/answerRecords/ar-voice-01",
        parameters={"ticket_id": "T-100"},
    )
    assert ok is True
    for idx in range(5):
        await stream.send_audio(bytes([idx]) * 3200)
    assert stream.shed_frames >= 3

    release_reader.set()
    await asyncio.sleep(0.03)
    await stream.close()

    # Verify the priority suggestion_input frame arrived intact without being shed
    has_suggestion_input = False
    for frame in received_frames:
        raw_turn = dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest.TurnInput.serialize(
            frame.input.turn
        )
        if list(iter_length_delimited_fields(raw_turn, 6)):
            has_suggestion_input = True
            break
    assert has_suggestion_input is True
