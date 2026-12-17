"""Tests for Wave 2: gemini-3.8-flash Judge, GDC-010 Live Translation, and GDC-012 Caller Turn TTS."""

from __future__ import annotations

import asyncio
import base64
from array import array
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from companion_gateway.config import ConsoleConfig
from companion_gateway.events.models import HumanMessageEventPayload, TranslationEventPayload
from companion_gateway.judge.archive import CallArchiveService
from companion_gateway.judge.evaluator import GeminiCallEvaluator
from companion_gateway.main import create_app
from companion_gateway.media import caller_turn_audio as caller_tts_mod
from companion_gateway.media.caller_turn_audio import (
    DEFAULT_CALLER_VOICE,
    DEFAULT_TTS_MODEL,
    FALLBACK_TTS_MODEL,
    FRAME_BYTES,
    SAMPLE_RATE_HZ,
    SILENCE_FRAMES,
    TTS_SYNTHESIZE_URL,
    build_caller_turn_audio_router,
    downmix_pcm16_to_mono,
    extract_pcm16k_from_wav,
    pcm16k_to_wav_bytes,
    resample_pcm16_mono,
    synthesize_caller_turn_audio,
)
from companion_gateway.provider.translation import (
    DEFAULT_TRANSLATION_MODEL,
    LiveTranslationService,
    extract_inline_suggestion_translation,
    translate_turn_payload,
)
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.store import EventLog


def test_gemini_call_evaluator_defaults_to_gemini_3_8_flash_on_global() -> None:
    archive = CallArchiveService(InMemoryDocumentBackend())
    evaluator = GeminiCallEvaluator(archive, enabled=True, location="us-central1")
    assert evaluator._model == "gemini-3.8-flash"
    assert evaluator._location == "global"


async def test_live_translation_role_strictness_wire_relay_backfill_and_voice_rotation() -> None:
    assert DEFAULT_TRANSLATION_MODEL == "gemini-3.8-flash"

    # 1. Role-strict translation: Spanish caller -> English
    es_caller = translate_turn_payload(
        "Mi tarjeta fue declinada en la farmacia",
        "END_USER",
        customer_language="es-US",
    )
    assert es_caller == {
        "translatedText": "My card was declined at the pharmacy",
        "sourceLanguage": "es-US",
        "targetLanguage": "en-US",
    }

    # 2. Clearly English caller turn MUST NEVER translate into Spanish
    en_caller = translate_turn_payload(
        "Hello, I need help with my account",
        "END_USER",
        customer_language="es-US",
    )
    assert en_caller == {}

    # 3. English human agent turn -> Spanish
    en_agent = translate_turn_payload(
        "How can I help you today?",
        "HUMAN_AGENT",
        customer_language="es-US",
    )
    assert en_agent == {
        "translatedText": "¿En qué puedo ayudarle hoy?",
        "sourceLanguage": "en-US",
        "targetLanguage": "es-US",
    }

    # 4. Inline TranslationContext extraction from AnalyzeContent suggestionResults
    inline = extract_inline_suggestion_translation(
        [
            {
                "generateSuggestionsResponse": {
                    "generatorSuggestion": {
                        "translationSuggestion": {
                            "translatedText": "Hello, I need help with my bill",
                            "sourceLanguage": "es-US",
                        }
                    }
                }
            }
        ],
        role="caller",
        customer_language="es-US",
    )
    assert inline == {
        "translatedText": "Hello, I need help with my bill",
        "sourceLanguage": "es-US",
        "targetLanguage": "en-US",
    }

    # 5. LiveTranslationService backfill + voice STT language rotation + single-hop vs pre-translate
    backend = InMemoryDocumentBackend()
    logs: dict[str, EventLog] = {}

    def _log_factory(cid: str) -> EventLog:
        if cid not in logs:
            logs[cid] = EventLog(cid)
        return logs[cid]

    rotated_languages: list[tuple[str, str]] = []

    async def _voice_setter(cid: str, lang: str) -> bool:
        rotated_languages.append((cid, lang))
        return True

    svc = LiveTranslationService(
        backend,
        event_log_factory=_log_factory,
        voice_language_setter=_voice_setter,
    )

    # Seed existing transcript turns prior to toggling translation ON
    call_log = _log_factory("call-tx-1")
    call_log.append(
        "message.upsert",
        HumanMessageEventPayload(
            message_id="msg-caller-1",
            author_role="end_user",
            text="Quiero cancelar mi servicio",
        ),
        visible_to=frozenset({"caller", "agent"}),
    )
    call_log.append(
        "message.upsert",
        HumanMessageEventPayload(
            message_id="msg-agent-1",
            author_role="human_agent",
            text="Let me check your account",
        ),
        visible_to=frozenset({"caller", "agent"}),
    )

    state = await svc.set_state(
        call_id="call-tx-1",
        enabled=True,
        customer_language="es",
        profile_has_translation=False,
    )
    assert state.customer_language == "es-US"
    assert rotated_languages == [("call-tx-1", "es-US")]

    replayed = call_log.replay(after_sequence=0)
    tx_events = [ev.payload for ev in replayed if isinstance(ev.payload, TranslationEventPayload)]
    assert len(tx_events) == 2
    assert tx_events[0].message_id == "msg-caller-1"
    assert tx_events[0].translated_text == "I want to cancel my service"
    assert tx_events[1].message_id == "msg-agent-1"
    assert tx_events[1].translated_text == "Permítame revisar su cuenta"

    # Pre-translate wire turn when profile_has_translation=False
    wire_text, wire_lang, pre = svc.prepare_wire_turn(
        call_id="call-tx-1",
        role="caller",
        text="Hola, necesito ayuda con mi factura",
    )
    assert wire_text == "Hello, I need help with my bill"
    assert wire_lang == "en-US"
    assert pre is not None

    # Single-hop wire turn when profile_has_translation=True
    await svc.set_state(
        call_id="call-tx-1",
        enabled=True,
        customer_language="es-US",
        profile_has_translation=True,
    )
    sh_text, sh_lang, sh_pre = svc.prepare_wire_turn(
        call_id="call-tx-1",
        role="caller",
        text="Hola, necesito ayuda con mi factura",
    )
    assert sh_text == "Hola, necesito ayuda con mi factura"
    assert sh_lang == "es-US"
    assert sh_pre is None

    # Toggling OFF restores caller STT language to en-US
    await svc.set_state(call_id="call-tx-1", enabled=False)
    assert rotated_languages[-1] == ("call-tx-1", "en-US")


def test_caller_turn_audio_stdlib_array_resampling_and_four_tier_cascade() -> None:
    import ast

    src_text = Path(caller_tts_mod.__file__).read_text(encoding="utf-8")
    imported_modules = {
        (node.module if isinstance(node, ast.ImportFrom) else alias.name)
        for node in ast.walk(ast.parse(src_text))
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    legacy_mod = "audio" + "op"
    assert legacy_mod not in imported_modules
    assert legacy_mod not in src_text
    assert DEFAULT_TTS_MODEL == "gemini-3.8-flash-tts"
    assert FALLBACK_TTS_MODEL == "gemini-3.8-flash-lite-tts"
    assert DEFAULT_CALLER_VOICE == "Charon"

    # Stereo -> mono downmix via array('h')
    stereo = array("h", [1000, 3000, -2000, -4000]).tobytes()
    mono = downmix_pcm16_to_mono(stereo, 2)
    mono_samples = array("h")
    mono_samples.frombytes(mono)
    assert list(mono_samples) == [2000, -3000]

    # 24kHz -> 16kHz linear resampling via array('h')
    pcm_24k = array("h", [500] * 2400).tobytes()  # 100ms @ 24kHz
    pcm_16k = resample_pcm16_mono(pcm_24k, 24000, SAMPLE_RATE_HZ)
    assert len(pcm_16k) == 3200  # 100ms @ 16kHz (1600 samples * 2 bytes)

    wav_24k = pcm16k_to_wav_bytes(pcm_24k, 24000)
    extracted = extract_pcm16k_from_wav(wav_24k)
    assert len(extracted) == 3200

    raw_24k_b64 = base64.b64encode(pcm_24k).decode("ascii")
    wav_16k_b64 = base64.b64encode(pcm16k_to_wav_bytes(pcm_16k, SAMPLE_RATE_HZ)).decode("ascii")

    # Tier 1: gemini-3.8-flash-tts on locations/global succeeds
    seen_urls: list[str] = []

    def _tier1_post(url: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        seen_urls.append(url)
        assert "/locations/global/publishers/google/models/gemini-3.8-flash-tts:generateContent" in url
        assert payload["generationConfig"]["speechConfig"]["voiceConfig"]["voice"] == "Charon"
        return {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "inlineData": {
                                    "mimeType": "audio/L16;rate=24000",
                                    "data": raw_24k_b64,
                                }
                            }
                        ]
                    }
                }
            ]
        }

    res1 = synthesize_caller_turn_audio(
        "[sigh] Hello there!",
        project_id="cymbal-demo",
        http_post=_tier1_post,
    )
    assert res1["model_used"] == "gemini-3.8-flash-tts"
    assert len(res1["pcm_16k"]) == 3200

    # Tier 2: Tier 1 fails -> gemini-3.8-flash-lite-tts succeeds
    def _tier2_post(url: str, _payload: dict[str, Any]) -> dict[str, Any] | None:
        if "gemini-3.8-flash-tts:" in url:
            return None
        if "gemini-3.8-flash-lite-tts:" in url:
            return {
                "candidates": [
                    {"content": {"parts": [{"inlineData": {"mimeType": "audio/L16;rate=24000", "data": raw_24k_b64}}]}}
                ]
            }
        return None

    res2 = synthesize_caller_turn_audio(
        "Fallback to flash lite tts",
        project_id="cymbal-demo",
        http_post=_tier2_post,
    )
    assert res2["model_used"] == "gemini-3.8-flash-lite-tts"

    # Tier 3: Vertex TTS fails -> Cloud TTS es-US-Chirp3-HD-Charon succeeds
    def _tier3_post(url: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        if url == TTS_SYNTHESIZE_URL:
            assert payload["voice"]["name"] == "es-US-Chirp3-HD-Charon"
            return {"audioContent": wav_16k_b64}
        return None

    res3 = synthesize_caller_turn_audio(
        "Hola, necesito ayuda",
        language_code="es-US",
        project_id="cymbal-demo",
        http_post=_tier3_post,
    )
    assert res3["model_used"] == "es-US-Chirp3-HD-Charon"

    # Tier 4: Offline deterministic PCM fallback
    res4 = synthesize_caller_turn_audio(
        "Offline caller synthesis check",
        project_id="",
        http_post=lambda _u, _p: None,
    )
    assert res4["model_used"] == "deterministic-offline"
    raw_wav = base64.b64decode(res4["audio_wav_base64"])
    assert raw_wav[:4] == b"RIFF" and raw_wav[8:12] == b"WAVE"


def test_http_routes_for_translation_and_caller_turn_audio_with_pcm_injection() -> None:
    app = create_app(ConsoleConfig())
    origin = {"Origin": "http://127.0.0.1:5173"}
    with TestClient(app) as client:
        tx_on = client.post(
            "/api/v1/translation",
            json={"call_id": "call-voice-99", "enabled": True, "customer_language": "es-US"},
            headers=origin,
        )
        assert tx_on.status_code == 200
        assert tx_on.json()["enabled"] is True
        assert tx_on.json()["customerLanguage"] == "es-US"
        assert tx_on.json()["model"] == "gemini-3.8-flash"

        preview = client.post(
            "/api/v1/translation/preview",
            json={"text": "How can I help you today?", "role": "agent", "customer_language": "es-US"},
            headers=origin,
        )
        assert preview.status_code == 200
        assert preview.json()["translatedText"] == "¿En qué puedo ayudarle hoy?"

        # Caller turn audio auto-selects customer_language ("es-US") when translation is enabled on call_id
        tts_resp = client.post(
            "/api/v1/voice/caller-turn-audio",
            json={"session_id": "call-voice-99", "text": "[pause] Hola, necesito ayuda con mi cuenta"},
            headers=origin,
        )
        assert tts_resp.status_code == 200
        body = tts_resp.json()
        assert body["ok"] is True
        assert body["language_code"] == "es-US"
        assert body["languageCode"] == "es-US"
        assert body["sample_rate_hz"] == SAMPLE_RATE_HZ
        assert body["duration_ms"] > 0
        wav_bytes = base64.b64decode(body["audio_wav_base64"])
        assert wav_bytes[:4] == b"RIFF"

    # Dedicated injection check verifying 3,200-byte frames + 8 trailing silence frames
    injected_calls: list[tuple[str, int, int, int]] = []

    class _FakeMediaService:
        async def inject_caller_pcm(
            self,
            call_id: str,
            pcm_16k: bytes,
            *,
            frame_bytes: int = 3200,
            silence_frames: int = 8,
            pace_seconds: float = 0.0,
        ) -> int:
            del pace_seconds
            injected_calls.append((call_id, len(pcm_16k), frame_bytes, silence_frames))
            return len(pcm_16k) + (frame_bytes * silence_frames)

    mini = FastAPI()
    mini.include_router(
        build_caller_turn_audio_router(
            media_service=_FakeMediaService(),  # type: ignore[arg-type]
            project_id="",
            http_post=lambda _u, _p: None,
        )
    )
    with TestClient(mini) as mini_client:
        inj = mini_client.post(
            "/api/v1/voice/caller-turn-audio",
            json={"call_id": "call-inject-1", "text": "Testing caller stream injection"},
        )
        assert inj.status_code == 200
        inj_body = inj.json()
        assert inj_body["injected_via"] == "caller_bidi_pcm"
        assert len(injected_calls) == 1
        cid, pcm_len, fbytes, sframes = injected_calls[0]
        assert cid == "call-inject-1"
        assert fbytes == FRAME_BYTES == 3200
        assert sframes == SILENCE_FRAMES == 8
        assert inj_body["injected_bytes"] == pcm_len + (3200 * 8)


@pytest.mark.asyncio
async def test_caller_pcm_injection_through_rotating_and_bidi_stream_has_zero_shed_frames() -> None:
    """Regression for GDC-012 B1: pace_seconds=0.0 enqueues all PCM + silence frames losslessly."""
    from collections.abc import AsyncIterator

    from companion_gateway.media.provider_stream import (
        AgentAssistBidiStream,
        BidiStreamContext,
        RotatingProviderAudioStream,
    )
    from companion_gateway.media.registry import (
        MediaRegistration,
        MediaSessionKey,
        MediaSessionRegistry,
    )

    class _FakeBidiClient:
        def __init__(self) -> None:
            self.requests: list[Any] = []
            self.pause = asyncio.Event()
            self.pause.set()
            self.responses_done = asyncio.Event()
            self.consumer: asyncio.Task[None] | None = None

        async def bidi_streaming_analyze_content(
            self, *, requests: AsyncIterator[Any]
        ) -> AsyncIterator[Any]:
            async def consume() -> None:
                async for req in requests:
                    self.requests.append(req)
                    await self.pause.wait()

            self.consumer = asyncio.create_task(consume())

            async def responses() -> AsyncIterator[Any]:
                await self.responses_done.wait()
                if False:
                    yield None

            return responses()

    class _NoopSocket:
        async def send_bytes(self, value: bytes) -> None:
            del value

        async def send_json(self, value: dict[str, object]) -> None:
            del value

        async def close(self, code: int = 1000, reason: str | None = None) -> None:
            del code, reason

    clients: list[_FakeBidiClient] = []
    streams: list[AgentAssistBidiStream] = []

    async def _open_stream(
        context: BidiStreamContext, *, language_code: str = "en-US"
    ) -> AgentAssistBidiStream:
        fake_client = _FakeBidiClient()
        bidi = AgentAssistBidiStream(
            participant_name="projects/cymbal-demo/locations/global/conversations/c1/participants/p1",
            on_response=lambda _ev: asyncio.sleep(0),
            client_factory=lambda *_args: fake_client,
            idle_seconds=60.0,
            close_drain_seconds=0.25,
            stream_context=context,
            language_code=language_code,
        )
        clients.append(fake_client)
        streams.append(bidi)
        return bidi

    rotating = RotatingProviderAudioStream(open_stream=_open_stream)
    await rotating.start()
    assert len(streams) == 1

    from datetime import UTC, datetime

    registry = MediaSessionRegistry()
    key = MediaSessionKey(call_id="call-b1-lossless", role="caller")
    assert await registry.claim(key)
    await registry.install(
        MediaRegistration(
            key=key,
            participant_session_id="sess-1",
            controller_id="ctrl-1",
            controller_epoch=1,
            generation=1,
            lease_expires_at=datetime(2099, 1, 1, tzinfo=UTC),
            muted=False,
            routing_mode="paired",
        ),
        socket=_NoopSocket(),
        provider=rotating,
    )

    # Pause gRPC request consumer while bursting 10 speech frames + 8 silence frames at pace_seconds=0.0
    clients[0].pause.clear()
    speech_frames = [bytes([idx + 1]) * 3_200 for idx in range(10)]
    multi_frame_pcm = b"".join(speech_frames)

    injected_total = await registry.inject_provider_pcm(
        key,
        multi_frame_pcm,
        frame_bytes=3_200,
        silence_frames=8,
        pace_seconds=0.0,
    )
    assert injected_total == 18 * 3_200
    assert streams[0].shed_frames == 0

    clients[0].pause.set()
    for _ in range(50):
        if len(clients[0].requests) >= 2 + 18:
            break
        await asyncio.sleep(0.01)

    # Request 0 = config, Request 1 = silence primer, Requests 2..19 = 10 speech + 8 silence frames
    delivered_audio = [req.input.audio for req in clients[0].requests[2:]]
    assert len(delivered_audio) == 18
    assert delivered_audio[:10] == speech_frames
    assert delivered_audio[10:] == [b"\x00" * 3_200] * 8
    assert streams[0].shed_frames == 0
    assert rotating._audio_sample_index == 18 * 1_600

    # Also verify rotation overlap replay into a replacement AgentAssistBidiStream sheds 0 frames
    await rotating.set_language_code("es-US")
    assert len(streams) == 2
    for _ in range(50):
        if len(clients[1].requests) >= 2 + 10:
            break
        await asyncio.sleep(0.01)
    assert streams[1].shed_frames == 0
    assert len([req.input.audio for req in clients[1].requests[2:]]) == 10

    for c in clients:
        c.responses_done.set()
    await rotating.close()
