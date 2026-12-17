"""BiDi output uses the accepted durable provider/event path."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from companion_gateway.calls.models import (
    AgentPresenceRecord,
    CallRecord,
    MediaReadinessRecord,
    ParticipantMediaReadinessRecord,
    ProviderBindingRecord,
    RoomLifecycleRecord,
)
from companion_gateway.events.models import (
    CompanionMessageEventPayload,
    HumanMessageEventPayload,
    OperationUpdateEventPayload,
)
from companion_gateway.media.provider_stream import BidiRecognition, NormalizedBidiResponse
from companion_gateway.provider.dialogflow import ProviderBinding
from companion_gateway.provider_events.application import (
    InternalProviderDeliveryRejected,
    ProviderEventApplication,
)
from companion_gateway.provider_events.bidi import BidiProviderEventAdapter, BidiProviderResponseError
from companion_gateway.provider_events.normalizer import ProviderNormalizationConfiguration
from companion_gateway.provider_events.repository import ProviderEventRepository
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.firestore_events import FirestoreEventRepository
from companion_gateway.runtime.store import StoredEventRecord

PROJECT = "neutral-demo"
LOCATION = "us-central1"
NAMESPACE = "demo"
CALL_ID = "call_00000001"
CONVERSATION = f"projects/{PROJECT}/locations/{LOCATION}/conversations/provider-call"
MESSAGE = f"{CONVERSATION}/messages/provider-message"
PROFILE = f"projects/{PROJECT}/locations/{LOCATION}/conversationProfiles/neutral-profile"
NOW = datetime(2026, 8, 29, 12, tzinfo=UTC)


class _Publisher:
    def __init__(self) -> None:
        self.records: list[StoredEventRecord] = []

    def publish(self, record: StoredEventRecord) -> None:
        self.records.append(record)


def _binding() -> ProviderBinding:
    return ProviderBinding(
        conversation_id="provider-call",
        conversation_name=CONVERSATION,
        agent_participant_id="human-agent",
        agent_participant_name=f"{CONVERSATION}/participants/human-agent",
        caller_participant_id="end-user",
        caller_participant_name=f"{CONVERSATION}/participants/end-user",
    )


def _provider_binding() -> ProviderBindingRecord:
    return ProviderBindingRecord(
        conversation_id="provider-call",
        conversation_name=CONVERSATION,
        agent_participant_id="human-agent",
        agent_participant_name=f"{CONVERSATION}/participants/human-agent",
        caller_participant_id="end-user",
        caller_participant_name=f"{CONVERSATION}/participants/end-user",
    )


def _call_record(*, connecting: bool = False) -> CallRecord:
    """A durable call family; ``connecting`` leaves the agent leg not yet ready."""

    both_ready = not connecting
    return CallRecord(
        id=CALL_ID,
        room_slug="demo-room",
        room_generation=1,
        caller_session_id="caller-session-0001",
        agent_session_id="agent-session-0001",
        modality="voice",
        state="connecting" if connecting else "active",
        pair_binding_state="ready",
        provider_setup_state="ready",
        provider_binding=_provider_binding(),
        media_readiness_state="ready" if both_ready else "not_ready",
        media_readiness=MediaReadinessRecord(
            caller=ParticipantMediaReadinessRecord(generation=1, ready=True),
            agent=ParticipantMediaReadinessRecord(generation=1, ready=both_ready),
        ),
        media_setup_started=True,
        offer_expires_at=NOW + timedelta(seconds=30),
        created_at=NOW,
        updated_at=NOW,
        accepted_at=NOW,
        active_at=None if connecting else NOW,
    )


def _register_runtime(
    backend: InMemoryDocumentBackend,
    repository: ProviderEventRepository,
    *,
    connecting: bool = False,
) -> None:
    repository.register_binding(
        application_conversation_id=CALL_ID,
        conversation_profile_name=PROFILE,
        binding=_binding(),
    )
    backend.set(
        f"namespaces/{NAMESPACE}/components/callLifecycle/calls/{CALL_ID}",
        _call_record(connecting=connecting).model_dump(mode="python"),
    )
    backend.set(
        f"namespaces/{NAMESPACE}/components/callLifecycle/state/room",
        RoomLifecycleRecord(
            room_slug="demo-room",
            room_generation=1,
            active_call_id=CALL_ID,
            updated_at=NOW,
        ).model_dump(mode="python"),
    )
    backend.set(
        f"namespaces/{NAMESPACE}/components/callLifecycle/state/agentPresence",
        AgentPresenceRecord(
            agent_session_id="agent-session-0001",
            room_slug="demo-room",
            room_generation=1,
            state="active",
            controller_id="agent-controller-0001",
            controller_epoch=1,
            lease_expires_at=NOW + timedelta(seconds=45),
            reserved_call_id=CALL_ID,
            version=1,
            updated_at=NOW,
        ).model_dump(mode="python"),
    )


def _mark_second_leg_ready(backend: InMemoryDocumentBackend) -> None:
    """Transition the call to active, as if the agent's media leg connected."""

    backend.set(
        f"namespaces/{NAMESPACE}/components/callLifecycle/calls/{CALL_ID}",
        _call_record(connecting=False).model_dump(mode="python"),
    )


def _adapter(
    backend: InMemoryDocumentBackend,
    publisher: _Publisher,
    *,
    connecting: bool = False,
) -> tuple[BidiProviderEventAdapter, ProviderEventRepository]:
    repository = ProviderEventRepository(
        backend,
        namespace=NAMESPACE,
        project_id=PROJECT,
        location_id=LOCATION,
    )
    _register_runtime(backend, repository, connecting=connecting)
    application = ProviderEventApplication(
        repository=repository,
        normalization_configuration=ProviderNormalizationConfiguration(
            project_id=PROJECT,
            location=LOCATION,
        ),
        publisher=publisher,
    )
    return BidiProviderEventAdapter(application=application), repository


def _suggestions() -> dict[str, object]:
    return {
        "humanAgentSuggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "latestMessage": MESSAGE,
                    "companionSuggestion": {
                        "guidances": [
                            {
                                "guidanceId": "guidance-one",
                                "displayTitle": "Check the delivery",
                                "suggestedAction": "Verify the current delivery state.",
                                "knowledgeSources": [
                                    {
                                        "title": "Delivery policy",
                                        "uri": "https://example.test/delivery",
                                        "snippet": "Use the verified status.",
                                    }
                                ],
                                "toolCalls": [
                                    {
                                        "toolCallInfo": {
                                            "toolCall": {
                                                "toolDisplayName": "Check delivery",
                                                "action": "check_delivery",
                                                "state": "TRIGGERED",
                                            }
                                        }
                                    }
                                ],
                            }
                        ]
                    },
                }
            }
        ],
        "generatorSuggestionAnswers": [
            {
                "generatorSuggestion": {
                    "summarySuggestion": {
                        "summarySections": [{"section": "Issue", "summary": "The delivery is delayed."}]
                    }
                }
            }
        ],
    }


@pytest.mark.asyncio
async def test_bidi_transcript_and_supported_assistance_commit_with_exact_audiences() -> None:
    backend = InMemoryDocumentBackend()
    publisher = _Publisher()
    adapter, _repository = _adapter(backend, publisher)
    response = NormalizedBidiResponse(
        recognition=BidiRecognition(
            text="Where is my delivery?",
            is_final=True,
            speech_end_offset_seconds=2.5,
            speech_end_offset_sample_index=40_000,
            stream_generation=0,
            stream_start_sample_index=0,
            overlap_end_sample_index=0,
        ),
        message={
            "name": MESSAGE,
            "content": "Where is my delivery?",
            "authorRole": "human_agent",
            "visibleTo": ["caller"],
            "sentimentAnalysis": {"queryTextSentiment": {"score": -0.5, "magnitude": 0.8}},
        },
        suggestion_payload=_suggestions(),
    )

    await adapter.ingest(
        application_conversation_id=CALL_ID,
        provider_conversation_name=CONVERSATION,
        participant_role="caller",
        response=response,
    )

    assert [record.envelope.payload.type for record in publisher.records] == [
        "human_message",
        "sentiment",
        "summary",
        "proactive_guidance",
        "tool_execution",
    ]
    transcript = publisher.records[0]
    assert transcript.visible_to == frozenset({"caller", "agent"})
    assert transcript.envelope.payload.author_role == "end_user"  # type: ignore[union-attr]
    assert transcript.envelope.payload.message_id.startswith("voice-transcript-")  # type: ignore[union-attr]
    assert all(record.visible_to == frozenset({"agent"}) for record in publisher.records[1:])
    guidance = publisher.records[3].envelope.payload
    assert guidance.suggested_action.guideline == "Verify the current delivery state."  # type: ignore[union-attr]
    assert guidance.knowledge_sources[0].title == "Delivery policy"  # type: ignore[union-attr]
    assert publisher.records[4].envelope.payload.execution.action == "check_delivery"  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_bidi_suggestion_registers_server_derived_ordinary_correlation() -> None:
    backend = InMemoryDocumentBackend()
    publisher = _Publisher()
    adapter, _repository = _adapter(backend, publisher)

    await adapter.ingest(
        application_conversation_id=CALL_ID,
        provider_conversation_name=CONVERSATION,
        participant_role="agent",
        response=NormalizedBidiResponse(suggestion_payload=_suggestions()),
    )

    assert [record.envelope.payload.type for record in publisher.records] == [
        "summary",
        "proactive_guidance",
        "tool_execution",
    ]
    dump = backend.dump()
    correlation = next(value for path, value in dump.items() if "providerMessageCorrelations" in path)
    assert correlation["application_conversation_id"] == CALL_ID
    assert correlation["provider_conversation_name"] == CONVERSATION
    assert correlation["operation_id"] is None
    assert correlation["inquiry_id"] is None


@pytest.mark.asyncio
async def test_bidi_suggestion_preserves_existing_reactive_correlation() -> None:
    backend = InMemoryDocumentBackend()
    publisher = _Publisher()
    adapter, repository = _adapter(backend, publisher)
    repository.register_message_correlation(
        application_conversation_id=CALL_ID,
        provider_conversation_name=CONVERSATION,
        provider_message_name=MESSAGE,
        operation_id="operation-0001",
        inquiry_id="inquiry-0001",
    )

    await adapter.ingest(
        application_conversation_id=CALL_ID,
        provider_conversation_name=CONVERSATION,
        participant_role="agent",
        response=NormalizedBidiResponse(
            suggestion_payload={
                "humanAgentSuggestionResults": [
                    {
                        "generateCompanionSuggestionsResponse": {
                            "latestMessage": MESSAGE,
                            "companionSuggestion": {
                                "reactiveResponse": {"response": "Use the verified delivery state."}
                            },
                        }
                    }
                ]
            }
        ),
    )

    assert len(publisher.records) == 2
    answer = publisher.records[0].envelope.payload
    completion = publisher.records[1].envelope.payload
    assert isinstance(answer, CompanionMessageEventPayload)
    assert isinstance(completion, OperationUpdateEventPayload)
    assert answer.operation_id == "operation-0001"
    assert completion.operation_id == "operation-0001"
    assert all(record.visible_to == frozenset({"agent"}) for record in publisher.records)


@pytest.mark.asyncio
async def test_exact_and_near_offset_rotation_duplicates_are_durable_across_restart() -> None:
    backend = InMemoryDocumentBackend()
    first_publisher = _Publisher()
    first, _repository = _adapter(backend, first_publisher)

    old_stream = NormalizedBidiResponse(
        recognition=BidiRecognition(
            text="Please check that.",
            is_final=True,
            speech_end_offset_seconds=10.0,
            speech_end_offset_sample_index=160_000,
            stream_generation=0,
            stream_start_sample_index=0,
            overlap_end_sample_index=0,
        )
    )
    replacement_stream = NormalizedBidiResponse(
        recognition=BidiRecognition(
            text="Please check that.",
            is_final=True,
            speech_end_offset_seconds=0.202,
            speech_end_offset_sample_index=3_232,
            stream_generation=1,
            stream_start_sample_index=156_800,
            overlap_end_sample_index=163_200,
        )
    )

    await asyncio.gather(
        first.ingest(
            application_conversation_id=CALL_ID,
            provider_conversation_name=CONVERSATION,
            participant_role="caller",
            response=old_stream,
        ),
        first.ingest(
            application_conversation_id=CALL_ID,
            provider_conversation_name=CONVERSATION,
            participant_role="caller",
            response=old_stream,
        ),
    )
    second_publisher = _Publisher()
    second, _repository = _adapter(backend, second_publisher)
    await second.ingest(
        application_conversation_id=CALL_ID,
        provider_conversation_name=CONVERSATION,
        participant_role="caller",
        response=replacement_stream,
    )

    replay = FirestoreEventRepository(
        backend,
        namespace=NAMESPACE,
        conversation_id=CALL_ID,
    ).replay_page(after_sequence=0, limit=200)
    assert len(replay.records) == 1
    assert len(first_publisher.records) == 1
    assert second_publisher.records == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("replacement_generation", "replacement_sample_index"),
    [(0, 160_000), (1, 160_000), (1, 160_032)],
    ids=["same-generation-position", "adjacent-exact-position", "adjacent-near-overlap"],
)
async def test_position_or_adjacent_overlap_revision_upserts_one_logical_message_across_restart(
    replacement_generation: int,
    replacement_sample_index: int,
) -> None:
    backend = InMemoryDocumentBackend()
    first_publisher = _Publisher()
    first, _repository = _adapter(backend, first_publisher)
    original = NormalizedBidiResponse(
        recognition=BidiRecognition(
            text="Please check that",
            is_final=True,
            speech_end_offset_seconds=10.0,
            speech_end_offset_sample_index=160_000,
            stream_generation=0,
        )
    )
    replacement = NormalizedBidiResponse(
        recognition=BidiRecognition(
            text="Please check that now.",
            is_final=True,
            speech_end_offset_seconds=(
                (replacement_sample_index - 156_800) / 16_000
                if replacement_generation == 1
                else replacement_sample_index / 16_000
            ),
            speech_end_offset_sample_index=(
                replacement_sample_index - 156_800
                if replacement_generation == 1
                else replacement_sample_index
            ),
            stream_generation=replacement_generation,
            stream_start_sample_index=156_800 if replacement_generation == 1 else 0,
            overlap_end_sample_index=163_200 if replacement_generation == 1 else 0,
        )
    )
    original_message_id = await first.ingest(
        application_conversation_id=CALL_ID,
        provider_conversation_name=CONVERSATION,
        participant_role="caller",
        response=original,
    )

    revised_publisher = _Publisher()
    revised, _repository = _adapter(backend, revised_publisher)
    revised_message_id = await revised.ingest(
        application_conversation_id=CALL_ID,
        provider_conversation_name=CONVERSATION,
        participant_role="caller",
        response=replacement,
    )
    retry_publisher = _Publisher()
    retry, _repository = _adapter(backend, retry_publisher)
    retry_message_id = await retry.ingest(
        application_conversation_id=CALL_ID,
        provider_conversation_name=CONVERSATION,
        participant_role="caller",
        response=replacement,
    )

    replay = FirestoreEventRepository(
        backend,
        namespace=NAMESPACE,
        conversation_id=CALL_ID,
    ).replay_page(after_sequence=0, limit=200)
    assert len(replay.records) == 2
    payloads = [record.envelope.payload for record in replay.records]
    assert all(isinstance(payload, HumanMessageEventPayload) for payload in payloads)
    assert [payload.text for payload in payloads if isinstance(payload, HumanMessageEventPayload)] == [
        "Please check that",
        "Please check that now.",
    ]
    message_ids = {
        payload.message_id for payload in payloads if isinstance(payload, HumanMessageEventPayload)
    }
    assert len(message_ids) == 1
    assert message_ids == {original_message_id, revised_message_id, retry_message_id}
    assert len(first_publisher.records) == 1
    assert len(revised_publisher.records) == 1
    assert retry_publisher.records == []
    receipts = [value for path, value in backend.dump().items() if "providerEventReceipts" in path]
    assert len(receipts) == 2
    assert len({receipt["message_id"] for receipt in receipts}) == 2
    assert {receipt["message_id"] for receipt in receipts}.isdisjoint(message_ids)
    assert all(str(receipt["message_id"]).startswith("voice-delivery-") for receipt in receipts)


@pytest.mark.asyncio
async def test_repeated_phrase_outside_adjacent_rotation_overlap_is_not_collapsed() -> None:
    backend = InMemoryDocumentBackend()
    publisher = _Publisher()
    adapter, _repository = _adapter(backend, publisher)
    first = BidiRecognition(
        text="Okay.",
        is_final=True,
        speech_end_offset_seconds=1.0,
        speech_end_offset_sample_index=16_000,
        stream_generation=0,
        stream_start_sample_index=0,
        overlap_end_sample_index=0,
    )
    later = BidiRecognition(
        text="Okay.",
        is_final=True,
        speech_end_offset_seconds=4.0,
        speech_end_offset_sample_index=64_000,
        stream_generation=0,
        stream_start_sample_index=0,
        overlap_end_sample_index=0,
    )

    for recognition in (first, later):
        await adapter.ingest(
            application_conversation_id=CALL_ID,
            provider_conversation_name=CONVERSATION,
            participant_role="caller",
            response=NormalizedBidiResponse(recognition=recognition),
        )

    assert len(publisher.records) == 2
    first_payload = publisher.records[0].envelope.payload
    second_payload = publisher.records[1].envelope.payload
    assert isinstance(first_payload, HumanMessageEventPayload)
    assert isinstance(second_payload, HumanMessageEventPayload)
    assert first_payload.message_id != second_payload.message_id


@pytest.mark.asyncio
async def test_corrupt_transcript_dedup_schema_fails_closed() -> None:
    backend = InMemoryDocumentBackend()
    publisher = _Publisher()
    adapter, _repository = _adapter(backend, publisher)
    recognition = BidiRecognition(
        text="Stable content.",
        is_final=True,
        speech_end_offset_seconds=1.0,
        speech_end_offset_sample_index=16_000,
    )
    await adapter.ingest(
        application_conversation_id=CALL_ID,
        provider_conversation_name=CONVERSATION,
        participant_role="caller",
        response=NormalizedBidiResponse(recognition=recognition),
    )
    index_path = next(path for path in backend.dump() if "providerBidiTranscriptIndexes" in path)
    backend.set(index_path, {"schema_version": "future_lossy_schema"})

    with pytest.raises(InternalProviderDeliveryRejected):
        await adapter.ingest(
            application_conversation_id=CALL_ID,
            provider_conversation_name=CONVERSATION,
            participant_role="caller",
            response=NormalizedBidiResponse(
                recognition=BidiRecognition(
                    text="Stable content.",
                    is_final=True,
                    speech_end_offset_seconds=1.001,
                    speech_end_offset_sample_index=16_016,
                    stream_generation=1,
                    stream_start_sample_index=15_000,
                    overlap_end_sample_index=17_000,
                )
            ),
        )

    assert len(publisher.records) == 1


@pytest.mark.asyncio
async def test_provider_conversation_audience_and_role_are_server_owned() -> None:
    backend = InMemoryDocumentBackend()
    publisher = _Publisher()
    adapter, _repository = _adapter(backend, publisher)
    private = "projects/private/locations/us-central1/conversations/other/messages/private"
    response = NormalizedBidiResponse(
        recognition=BidiRecognition(
            text="SENTINEL_PRIVATE_TEXT",
            is_final=True,
            speech_end_offset_seconds=1.0,
            speech_end_offset_sample_index=16_000,
        ),
        message={
            "name": private,
            "content": "SENTINEL_PRIVATE_PROVIDER_CONTENT",
            "authorRole": "human_agent",
            "visibleTo": ["caller"],
        },
    )

    with pytest.raises(BidiProviderResponseError) as caught:
        await adapter.ingest(
            application_conversation_id=CALL_ID,
            provider_conversation_name=CONVERSATION,
            participant_role="caller",
            response=response,
        )

    assert caught.value.code == "BIDI_PROVIDER_RESOURCE_MISMATCH"
    assert "private" not in str(caught.value).lower()
    assert publisher.records == []
    assert "SENTINEL" not in str(backend.dump())


@pytest.mark.asyncio
async def test_unsupported_bidi_shape_is_safe_and_oversized_content_is_rejected() -> None:
    backend = InMemoryDocumentBackend()
    publisher = _Publisher()
    adapter, _repository = _adapter(backend, publisher)

    await adapter.ingest(
        application_conversation_id=CALL_ID,
        provider_conversation_name=CONVERSATION,
        participant_role="agent",
        response=NormalizedBidiResponse(
            suggestion_payload={"futureOutput": {"detail": "SENTINEL_PRIVATE_PROVIDER_DETAIL"}}
        ),
    )

    assert len(publisher.records) == 1
    status = publisher.records[0].envelope.payload
    assert status.type == "companion_status"
    assert status.state == "unsupported"
    assert "SENTINEL" not in str(backend.dump())

    with pytest.raises(BidiProviderResponseError) as oversized:
        await adapter.ingest(
            application_conversation_id=CALL_ID,
            provider_conversation_name=CONVERSATION,
            participant_role="agent",
            response=NormalizedBidiResponse(suggestion_payload={"futureOutput": "X" * 1_048_577}),
        )
    assert oversized.value.code == "BIDI_PROVIDER_RESPONSE_TOO_LARGE"
    assert "XXXX" not in str(oversized.value)


@pytest.mark.asyncio
async def test_final_transcript_while_connecting_is_accepted_and_recorded_once() -> None:
    """REQ 21: a final on the first leg must not retry forever while the

    second leg is still connecting, and must not be recorded twice once the
    call becomes fully active.
    """

    backend = InMemoryDocumentBackend()
    publisher = _Publisher()
    adapter, repository = _adapter(backend, publisher, connecting=True)
    recognition = BidiRecognition(
        text="Where is my delivery?",
        is_final=True,
        speech_end_offset_seconds=2.5,
        speech_end_offset_sample_index=40_000,
    )

    first_transcript_id = await adapter.ingest(
        application_conversation_id=CALL_ID,
        provider_conversation_name=CONVERSATION,
        participant_role="caller",
        response=NormalizedBidiResponse(recognition=recognition),
    )

    assert first_transcript_id is not None
    assert len(publisher.records) == 1
    assert isinstance(publisher.records[0].envelope.payload, HumanMessageEventPayload)
    assert publisher.records[0].envelope.payload.text == "Where is my delivery?"

    # The second leg now finishes connecting and the call becomes active.
    _mark_second_leg_ready(backend)

    # A natural redelivery of the exact same final transcript must still
    # resolve to the one already-recorded transcript event, not a second one.
    redelivery_publisher = _Publisher()
    redelivery_adapter = BidiProviderEventAdapter(
        application=ProviderEventApplication(
            repository=repository,
            normalization_configuration=ProviderNormalizationConfiguration(
                project_id=PROJECT,
                location=LOCATION,
            ),
            publisher=redelivery_publisher,
        )
    )
    second_transcript_id = await redelivery_adapter.ingest(
        application_conversation_id=CALL_ID,
        provider_conversation_name=CONVERSATION,
        participant_role="caller",
        response=NormalizedBidiResponse(recognition=recognition),
    )

    assert second_transcript_id == first_transcript_id
    assert redelivery_publisher.records == []
