"""Caller turn speech synthesis and 16kHz PCM/WAV injection for Solo Presenter 2-Mic Voice (GDC-012).

Synthesizes scripted or typed caller utterances into 16kHz 16-bit mono LINEAR16
PCM using a 4-tier cascade:
  1. Vertex AI ``gemini-3.8-flash-tts`` (``location='global'``, voice ``Charon``)
  2. Vertex AI ``gemini-3.8-flash-lite-tts`` (``location='global'``, voice ``Charon``)
  3. Cloud Text-to-Speech v1 ``<lang>-Chirp3-HD-Charon`` (16kHz ``LINEAR16``)
  4. Deterministic 16kHz sine-envelope PCM fallback in offline/hermetic runs

Uses Python 3.13 stdlib ``array('h')`` exclusively for channel downmixing and
sample-rate conversion with zero deprecated stdlib audio C-extension dependencies.
"""

from __future__ import annotations

import asyncio
import base64
import json
import math
import os
import struct
import sys
import urllib.request
from array import array
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from companion_gateway.media.service import MediaService
from companion_gateway.presenter.models import PresenterError
from companion_gateway.presenter.service import PresenterService
from companion_gateway.provider.translation import LiveTranslationService
from companion_gateway.provider.tts_tags import strip_tts_inline_tags

SAMPLE_RATE_HZ = 16000
CHANNELS = 1
BITS_PER_SAMPLE = 16
BYTES_PER_SAMPLE = BITS_PER_SAMPLE // 8
FRAME_BYTES = 3200  # 100ms of 16kHz 16-bit mono PCM
SILENCE_FRAMES = 8  # 800ms of trailing silence frames for endpointing
DEFAULT_CALLER_VOICE = "Charon"
DEFAULT_TTS_MODEL = "gemini-3.8-flash-tts"
FALLBACK_TTS_MODEL = "gemini-3.8-flash-lite-tts"
TTS_SYNTHESIZE_URL = "https://texttospeech.googleapis.com/v1/text:synthesize"

_SHORT_LANG_TO_BCP47: dict[str, str] = {
    "en": "en-US",
    "es": "es-US",
    "fr": "fr-FR",
    "pt": "pt-BR",
    "de": "de-DE",
    "it": "it-IT",
    "ja": "ja-JP",
    "ko": "ko-KR",
    "zh": "cmn-CN",
    "cmn": "cmn-CN",
    "hi": "hi-IN",
    "ar": "ar-XA",
    "nl": "nl-NL",
    "pl": "pl-PL",
    "ru": "ru-RU",
    "tr": "tr-TR",
    "vi": "vi-VN",
}

_LANGUAGE_LABELS: dict[str, str] = {
    "es": "Spanish",
    "fr": "French",
    "pt": "Portuguese",
    "de": "German",
    "it": "Italian",
    "ja": "Japanese",
    "ko": "Korean",
    "zh": "Mandarin Chinese",
    "cmn": "Mandarin Chinese",
    "hi": "Hindi",
    "ar": "Arabic",
}

HttpPostFn = Callable[[str, dict[str, Any]], dict[str, Any] | None]


def normalize_tts_bcp47(language_code: str = "en-US") -> str:
    cleaned = (language_code or "").strip().replace("_", "-")
    if not cleaned:
        return "en-US"
    if "-" in cleaned:
        lang, region = cleaned.split("-", 1)
        return f"{lang.lower()}-{region.upper()}"
    return _SHORT_LANG_TO_BCP47.get(cleaned.lower(), "en-US")


def resolve_gemini_voice_name(voice_name: str = DEFAULT_CALLER_VOICE) -> str:
    cleaned = (voice_name or "").strip()
    if not cleaned or "journey" in cleaned.lower():
        return DEFAULT_CALLER_VOICE
    if "-" in cleaned:
        suffix = cleaned.split("-")[-1].strip()
        return suffix if len(suffix) > 2 else DEFAULT_CALLER_VOICE
    return cleaned


def resolve_tts_voice_name(voice_name: str = DEFAULT_CALLER_VOICE, language_code: str = "en-US") -> str:
    lang = normalize_tts_bcp47(language_code)
    cleaned = (voice_name or "").strip()
    if not cleaned or "journey" in cleaned.lower():
        return f"{lang}-Chirp3-HD-{DEFAULT_CALLER_VOICE}"
    if "-" not in cleaned:
        return f"{lang}-Chirp3-HD-{cleaned}"
    parts = cleaned.split("-")
    if len(parts) >= 3 and f"{parts[0]}-{parts[1]}".lower() != lang.lower():
        return f"{lang}-{'-'.join(parts[2:])}"
    return cleaned


def _samples_from_s16le(pcm: bytes) -> array[int]:
    even_pcm = pcm if len(pcm) % 2 == 0 else pcm[:-1]
    samples = array("h")
    samples.frombytes(even_pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def _samples_to_s16le(samples: array[int]) -> bytes:
    if sys.byteorder != "little":
        swapped = array("h", samples)
        swapped.byteswap()
        return swapped.tobytes()
    return samples.tobytes()


def downmix_pcm16_to_mono(pcm: bytes, channels: int) -> bytes:
    """Downmix interleaved multi-channel s16le PCM to mono using ``array('h')``."""

    if channels <= 1:
        return pcm if len(pcm) % 2 == 0 else pcm[:-1]
    frame_width = channels * 2
    usable = (len(pcm) // frame_width) * frame_width
    if usable == 0:
        return b""
    samples = _samples_from_s16le(pcm[:usable])
    frame_count = len(samples) // channels
    mono = array(
        "h",
        (
            max(
                -32768,
                min(32767, sum(samples[i * channels : (i + 1) * channels]) // channels),
            )
            for i in range(frame_count)
        ),
    )
    return _samples_to_s16le(mono)


def resample_pcm16_mono(pcm: bytes, src_rate: int, dst_rate: int = SAMPLE_RATE_HZ) -> bytes:
    """Linearly resample s16le mono PCM from ``src_rate`` to ``dst_rate`` via ``array('h')``."""

    even_pcm = pcm if len(pcm) % 2 == 0 else pcm[:-1]
    if src_rate <= 0 or dst_rate <= 0 or src_rate == dst_rate or len(even_pcm) < 4:
        return even_pcm
    src = _samples_from_s16le(even_pcm)
    src_len = len(src)
    dst_len = max(1, int(round(src_len * float(dst_rate) / float(src_rate))))
    if dst_len == 1:
        return _samples_to_s16le(array("h", [src[0]]))
    ratio = float(src_len - 1) / float(dst_len - 1)
    dst = array("h", [0] * dst_len)
    last_idx = src_len - 1
    for i in range(dst_len):
        pos = i * ratio
        idx = int(pos)
        if idx >= last_idx:
            dst[i] = src[last_idx]
        else:
            frac = pos - idx
            s0 = src[idx]
            s1 = src[idx + 1]
            dst[i] = max(-32768, min(32767, int(round(s0 + (s1 - s0) * frac))))
    return _samples_to_s16le(dst)


def strip_wav_header(raw_audio: bytes) -> bytes:
    pcm = raw_audio
    if len(raw_audio) >= 44 and raw_audio[:4] == b"RIFF" and raw_audio[8:12] == b"WAVE":
        offset = 12
        found = False
        while offset + 8 <= len(raw_audio):
            chunk_id = raw_audio[offset : offset + 4]
            chunk_size = struct.unpack_from("<I", raw_audio, offset + 4)[0]
            if chunk_id == b"data":
                start = offset + 8
                end = min(len(raw_audio), start + chunk_size) if chunk_size > 0 else len(raw_audio)
                pcm = raw_audio[start:end]
                found = True
                break
            offset += 8 + chunk_size + (chunk_size % 2)
        if not found:
            pcm = raw_audio[44:]
    return pcm if len(pcm) % 2 == 0 else pcm[:-1]


def extract_pcm16k_from_wav(raw_audio: bytes, *, default_src_rate: int = 24000) -> bytes:
    """Extract 16kHz s16le mono PCM from WAV or raw Gemini TTS PCM bytes."""

    src_rate = default_src_rate
    channels = 1
    if len(raw_audio) >= 44 and raw_audio[:4] == b"RIFF" and raw_audio[8:12] == b"WAVE":
        try:
            channels, src_rate = struct.unpack_from("<HI", raw_audio, 22)
        except struct.error:
            channels, src_rate = 1, SAMPLE_RATE_HZ
    pcm = strip_wav_header(raw_audio)
    if channels > 1:
        pcm = downmix_pcm16_to_mono(pcm, channels)
    if src_rate != SAMPLE_RATE_HZ and src_rate > 0:
        pcm = resample_pcm16_mono(pcm, src_rate, SAMPLE_RATE_HZ)
    return pcm


def pcm16k_to_wav_bytes(pcm_16k: bytes, sample_rate_hz: int = SAMPLE_RATE_HZ) -> bytes:
    pcm = pcm_16k if len(pcm_16k) % 2 == 0 else pcm_16k[:-1]
    data_size = len(pcm)
    byte_rate = sample_rate_hz * CHANNELS * BYTES_PER_SAMPLE
    block_align = CHANNELS * BYTES_PER_SAMPLE
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_size,
        b"WAVE",
        b"fmt ",
        16,
        1,
        CHANNELS,
        sample_rate_hz,
        byte_rate,
        block_align,
        BITS_PER_SAMPLE,
        b"data",
        data_size,
    )
    return header + pcm


def pcm16k_to_wav_base64(pcm_16k: bytes, sample_rate_hz: int = SAMPLE_RATE_HZ) -> str:
    return base64.b64encode(pcm16k_to_wav_bytes(pcm_16k, sample_rate_hz)).decode("ascii")


def deterministic_tone_pcm16k(text: str) -> bytes:
    words = [w for w in (text or "").strip().split() if w]
    frame_count = max(2, min(max(len(words), 2), 12))
    total_samples = (frame_count * FRAME_BYTES) // BYTES_PER_SAMPLE
    freq_hz = 220.0 + float((sum(ord(ch) for ch in (text or "caller")) % 7) * 20)
    amplitude = 2400.0
    two_pi_f = 2.0 * math.pi * freq_hz / float(SAMPLE_RATE_HZ)
    samples = array(
        "h",
        (
            int(
                amplitude
                * math.sin(math.pi * float(idx) / float(max(total_samples - 1, 1)))
                * math.sin(two_pi_f * float(idx))
            )
            for idx in range(total_samples)
        ),
    )
    return _samples_to_s16le(samples)


def _default_cloud_tts_post(url: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    project_id = (
        os.environ.get("GOOGLE_CLOUD_PROJECT") or os.environ.get("GCP_PROJECT_ID") or ""
    ).strip()
    try:
        import google.auth
        from google.auth.transport.requests import Request as GoogleAuthRequest

        credentials, detected_project = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"],
            quota_project_id=project_id or None,
        )
        credentials.refresh(GoogleAuthRequest())  # type: ignore[no-untyped-call]
        token = getattr(credentials, "token", None)
        if not token:
            return None
        quota_project = str(
            getattr(credentials, "quota_project_id", None) or detected_project or project_id
        )
        headers: dict[str, str] = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
        }
        if quota_project:
            headers["x-goog-user-project"] = quota_project
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12.0) as resp:  # noqa: S310
            loaded = json.loads(resp.read().decode("utf-8"))
            return loaded if isinstance(loaded, dict) else None
    except Exception:
        return None


def _extract_audio_b64_and_rate(
    response_data: dict[str, Any] | None, *, default_rate: int
) -> tuple[str | None, int]:
    if not isinstance(response_data, dict):
        return None, default_rate
    candidates = response_data.get("candidates")
    if isinstance(candidates, list) and candidates and isinstance(candidates[0], dict):
        content = candidates[0].get("content")
        if isinstance(content, dict):
            parts = content.get("parts")
            if isinstance(parts, list) and parts and isinstance(parts[0], dict):
                inline = parts[0].get("inlineData") or parts[0].get("inline_data")
                if isinstance(inline, dict):
                    data = inline.get("data")
                    mime = str(inline.get("mimeType") or inline.get("mime_type") or "")
                    rate = default_rate
                    if "rate=" in mime:
                        try:
                            rate = int(mime.split("rate=", 1)[1].split(";", 1)[0].strip())
                        except ValueError:
                            rate = default_rate
                    if isinstance(data, str) and data.strip():
                        return data.strip(), rate
    audio_b64 = response_data.get("audioContent")
    if isinstance(audio_b64, str) and audio_b64.strip():
        return audio_b64.strip(), SAMPLE_RATE_HZ
    return None, default_rate


def synthesize_caller_turn_audio(
    text: str,
    *,
    voice_name: str = DEFAULT_CALLER_VOICE,
    language_code: str = "en-US",
    model_name: str = DEFAULT_TTS_MODEL,
    project_id: str | None = None,
    http_post: HttpPostFn | None = None,
) -> dict[str, Any]:
    """Synthesize caller utterance text into 16kHz PCM + WAV base64 with 4-tier cascade."""

    cleaned = strip_tts_inline_tags(text or "").strip()
    lang = normalize_tts_bcp47(language_code)
    gemini_voice = resolve_gemini_voice_name(voice_name)
    cloud_voice = resolve_tts_voice_name(voice_name, lang)

    if not cleaned:
        silent = b"\x00" * FRAME_BYTES
        wav_b64 = pcm16k_to_wav_base64(silent, SAMPLE_RATE_HZ)
        return {
            "pcm_16k": silent,
            "audio_wav_base64": wav_b64,
            "audio_base64": wav_b64,
            "sample_rate_hz": SAMPLE_RATE_HZ,
            "duration_ms": 100,
            "language_code": lang,
            "voice_name": gemini_voice,
            "model_used": "silence",
        }

    resolved_project = (
        project_id
        or os.environ.get("GOOGLE_CLOUD_PROJECT")
        or os.environ.get("GCP_PROJECT_ID")
        or ("cymbal-demo" if http_post is not None else "")
    ).strip()
    post_fn = http_post or _default_cloud_tts_post

    pcm_16k: bytes | None = None
    model_used = "deterministic-offline"

    if resolved_project:
        models_to_try = [model_name]
        if model_name == DEFAULT_TTS_MODEL and FALLBACK_TTS_MODEL not in models_to_try:
            models_to_try.append(FALLBACK_TTS_MODEL)
        lang_label = _LANGUAGE_LABELS.get(lang.split("-", 1)[0].lower())
        style_prompt = (
            f"natural, conversational {lang_label}-speaking caller speaking clearly to a contact center representative"
            if lang_label
            else "natural, conversational caller speaking clearly to a contact center representative at a steady pace"
        )
        for candidate_model in models_to_try:
            if not candidate_model:
                continue
            vertex_url = (
                f"https://aiplatform.googleapis.com/v1/projects/{resolved_project}"
                f"/locations/global/publishers/google/models/{candidate_model}:generateContent"
            )
            vertex_payload: dict[str, Any] = {
                "contents": [
                    {
                        "role": "user",
                        "parts": [{"text": cleaned, "speechMetadata": {"style": style_prompt}}],
                    }
                ],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {"voiceConfig": {"voice": gemini_voice}},
                },
            }
            try:
                resp_data = post_fn(vertex_url, vertex_payload)
            except Exception:
                resp_data = None
            audio_b64, detected_rate = _extract_audio_b64_and_rate(resp_data, default_rate=24000)
            if audio_b64:
                try:
                    decoded = extract_pcm16k_from_wav(
                        base64.b64decode(audio_b64), default_src_rate=detected_rate
                    )
                    if decoded:
                        pcm_16k = decoded
                        model_used = candidate_model
                        break
                except Exception:
                    pass

    if pcm_16k is None:
        cloud_payload: dict[str, Any] = {
            "input": {"text": cleaned},
            "voice": {"languageCode": lang, "name": cloud_voice},
            "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": SAMPLE_RATE_HZ},
        }
        try:
            resp_data = post_fn(TTS_SYNTHESIZE_URL, cloud_payload)
        except Exception:
            resp_data = None
        audio_b64, _ = _extract_audio_b64_and_rate(resp_data, default_rate=SAMPLE_RATE_HZ)
        if audio_b64:
            try:
                decoded = extract_pcm16k_from_wav(
                    base64.b64decode(audio_b64), default_src_rate=SAMPLE_RATE_HZ
                )
                if decoded:
                    pcm_16k = decoded
                    model_used = cloud_voice
            except Exception:
                pass

    if pcm_16k is None:
        pcm_16k = deterministic_tone_pcm16k(cleaned)
        model_used = "deterministic-offline"

    wav_b64 = pcm16k_to_wav_base64(pcm_16k, SAMPLE_RATE_HZ)
    duration_ms = max(
        1, int(round((len(pcm_16k) / float(SAMPLE_RATE_HZ * BYTES_PER_SAMPLE)) * 1000.0))
    )
    return {
        "pcm_16k": pcm_16k,
        "audio_wav_base64": wav_b64,
        "audio_base64": wav_b64,
        "sample_rate_hz": SAMPLE_RATE_HZ,
        "duration_ms": duration_ms,
        "language_code": lang,
        "voice_name": gemini_voice,
        "fallback_voice_name": cloud_voice,
        "model_used": model_used,
    }


class CallerTurnAudioRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    session_id: str = Field(default="", max_length=128)
    call_id: str = Field(default="", max_length=128)
    text: str = Field(min_length=1, max_length=4000)
    voice_name: str = Field(default=DEFAULT_CALLER_VOICE, max_length=120)
    language_code: str | None = Field(default=None, max_length=32)
    inject_into_session: bool = True
    controller_id: str | None = Field(default=None, max_length=128)
    controller_epoch: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def require_session_or_call_id(self) -> CallerTurnAudioRequest:
        if not (self.call_id.strip() or self.session_id.strip()):
            raise ValueError("call_id or session_id is required")
        return self

    def resolved_call_id(self) -> str:
        return (self.call_id.strip() or self.session_id.strip())


def build_caller_turn_audio_router(
    *,
    media_service: MediaService | None = None,
    presenter_service: PresenterService | None = None,
    translation_service: LiveTranslationService | None = None,
    project_id: str | None = None,
    http_post: HttpPostFn | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/voice", tags=["voice"])

    @router.post("/caller-turn-audio")
    async def caller_turn_audio(body: CallerTurnAudioRequest, request: Request) -> Any:
        call_id = body.resolved_call_id()
        if presenter_service is not None:
            cookie_name = presenter_service.cookie_policy.session_name
            raw_cookie = request.cookies.get(cookie_name)
            ctrl_id = request.headers.get("X-Presenter-Controller-ID") or body.controller_id
            ctrl_epoch_raw = request.headers.get("X-Presenter-Controller-Epoch")
            ctrl_epoch = (
                int(ctrl_epoch_raw)
                if ctrl_epoch_raw and ctrl_epoch_raw.isdigit()
                else body.controller_epoch
            )
            if raw_cookie and ctrl_id and ctrl_epoch is not None:
                try:
                    presenter_service.require_controller(
                        raw_cookie,
                        controller_id=ctrl_id,
                        controller_epoch=ctrl_epoch,
                    )
                except PresenterError as err:
                    return JSONResponse(
                        status_code=err.status_code,
                        content={"error": {"code": err.code, "message": err.message}},
                    )

        requested_lang = (body.language_code or "").strip()
        if (
            translation_service is not None
            and translation_service.is_enabled(call_id)
            and (not requested_lang or requested_lang.lower() == "en-us")
        ):
            lang = normalize_tts_bcp47(translation_service.get_state(call_id).customer_language)
        else:
            lang = normalize_tts_bcp47(requested_lang or "en-US")

        synthesized = await asyncio.to_thread(
            synthesize_caller_turn_audio,
            body.text,
            voice_name=body.voice_name,
            language_code=lang,
            project_id=project_id,
            http_post=http_post,
        )

        injected_bytes = 0
        injected_via = "audio_only"
        if body.inject_into_session and media_service is not None:
            injected_bytes = await media_service.inject_caller_pcm(
                call_id,
                synthesized["pcm_16k"],
                frame_bytes=FRAME_BYTES,
                silence_frames=SILENCE_FRAMES,
                pace_seconds=0.0,
            )
            if injected_bytes > 0:
                injected_via = "caller_bidi_pcm"

        return {
            "ok": True,
            "session_id": body.session_id or call_id,
            "sessionId": body.session_id or call_id,
            "call_id": call_id,
            "callId": call_id,
            "audio_wav_base64": synthesized["audio_wav_base64"],
            "audioWavBase64": synthesized["audio_wav_base64"],
            "audio_base64": synthesized["audio_base64"],
            "audioBase64": synthesized["audio_base64"],
            "sample_rate_hz": synthesized["sample_rate_hz"],
            "sampleRateHz": synthesized["sample_rate_hz"],
            "duration_ms": synthesized["duration_ms"],
            "durationMs": synthesized["duration_ms"],
            "injected_bytes": injected_bytes,
            "injectedBytes": injected_bytes,
            "injected_via": injected_via,
            "injectedVia": injected_via,
            "language_code": synthesized["language_code"],
            "languageCode": synthesized["language_code"],
            "voice_name": synthesized["voice_name"],
            "voiceName": synthesized["voice_name"],
            "model_used": synthesized["model_used"],
            "modelUsed": synthesized["model_used"],
        }

    return router
