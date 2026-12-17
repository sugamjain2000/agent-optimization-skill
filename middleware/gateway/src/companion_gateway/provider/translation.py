"""Real-time bidirectional contact-center translation service and routes (GDC-010).

Provides role-strict translation:
  - ``END_USER`` (``caller``): ``customer_language -> en-US`` (never translating an
    already-English caller turn into ``customer_language``).
  - ``HUMAN_AGENT`` (``agent``): ``en-US -> customer_language``.

Uses native Dialogflow ``TranslationContext`` generator output when attached on
the ``ConversationProfile``, Vertex AI Gemini ``gemini-3.8-flash``
(``location="global"``, ``thinking_budget=0``) for live translation, and a
deterministic bilingual contact-center lexicon fallback for offline/hermetic
runs. Emits ``TranslationEventPayload`` (``kind="translation"``) onto the call's
durable ``EventLog`` and rotates 2-Mic caller STT language on toggle.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from companion_gateway.events.models import HumanMessageEventPayload, TranslationEventPayload
from companion_gateway.provider_events.summary_translation import normalize_translation_response
from companion_gateway.runtime.documents import DocumentBackend
from companion_gateway.runtime.store import EventAudience, EventLog

_LOGGER = logging.getLogger(__name__)

DEFAULT_TRANSLATION_MODEL = "gemini-3.8-flash"
_BOTH_AUDIENCES: frozenset[EventAudience] = frozenset({"caller", "agent"})

_NON_ENGLISH_MARKERS = re.compile(
    r"(?:\b(?:hola|gracias|por favor|necesito|quiero|cancelar|servicio|ayuda|factura|cuenta|cita|"
    r"reclamo|seguro|tarjeta|pago|hablar|problema|disculpe|tengo|puedo|mi|funciona|orden|farmacia|"
    r"declinad[oa]|bonjour|merci|besoin|facture|compte|aide|ol[aá]|obrigad[oa]|preciso|fatura|ajuda|"
    r"guten|danke|bitte|brauche|hilfe|rechnung|konto|ciao|grazie|aiuto|fattura)\b|[¿¡])",
    re.IGNORECASE,
)

_ENGLISH_MARKERS = re.compile(
    r"\b(?:hello|hi|hey|please|thank|thanks|need|want|help|with|my|the|is|are|can|could|would|"
    r"have|has|had|account|bill|order|service|agent|call|calling|today|what|where|when|why|how|"
    r"this|that|not|don't|doesn't|didn't|won't|can't|i'm|i've|you|your|me|we|they|card|declined)\b",
    re.IGNORECASE,
)

_EN_TO_ES_PHRASES: tuple[tuple[str, str], ...] = (
    ("thank you for calling, how can i help you today?", "Gracias por llamar, ¿en qué puedo ayudarle hoy?"),
    ("hello, how can i help you today?", "Hola, ¿en qué puedo ayudarle hoy?"),
    ("how can i help you today?", "¿En qué puedo ayudarle hoy?"),
    ("i need help with my account", "Necesito ayuda con mi cuenta"),
    ("i need help with my bill", "Necesito ayuda con mi factura"),
    ("can you verify your date of birth", "¿Puede verificar su fecha de nacimiento?"),
    ("let me check your account", "Permítame revisar su cuenta"),
    ("i have updated your account", "He actualizado su cuenta"),
    ("is there anything else i can help you with today?", "¿Hay algo más en lo que pueda ayudarle hoy?"),
)

_ES_TO_EN_PHRASES: tuple[tuple[str, str], ...] = (
    ("quiero cancelar mi servicio", "I want to cancel my service"),
    ("hola, necesito ayuda con mi factura", "Hello, I need help with my bill"),
    ("hola, necesito ayuda con mi cuenta", "Hello, I need help with my account"),
    ("necesito ayuda con mi factura", "I need help with my bill"),
    ("necesito ayuda con mi cuenta", "I need help with my account"),
    ("mi tarjeta fue declinada en la farmacia", "My card was declined at the pharmacy"),
    ("gracias por su ayuda", "Thank you for your help"),
    ("buenos días, necesito hablar con un agente", "Good morning, I need to speak with an agent"),
)

GeminiTranslatorFn = Callable[[str, str, str], str | None]
VoiceLanguageSetter = Callable[[str, str], Awaitable[bool]]


def is_clearly_english(text: str) -> bool:
    """Return ``True`` when ``text`` is clearly English and must not translate to ``en-US``."""

    cleaned = (text or "").strip()
    if not cleaned:
        return False
    if any(ord(ch) > 127 and ch.isalpha() for ch in cleaned):
        return False
    if _NON_ENGLISH_MARKERS.search(cleaned):
        return False
    return bool(_ENGLISH_MARKERS.search(cleaned))


def _normalize_customer_language(raw: str | None) -> str:
    cleaned = (raw or "").strip().replace("_", "-")
    if not cleaned or cleaned.lower().startswith("en"):
        return "es-US"
    if "-" in cleaned:
        lang, region = cleaned.split("-", 1)
        return f"{lang.lower()}-{region.upper()}"
    short_map = {
        "es": "es-US",
        "fr": "fr-FR",
        "pt": "pt-BR",
        "de": "de-DE",
        "it": "it-IT",
        "ja": "ja-JP",
        "ko": "ko-KR",
    }
    return short_map.get(cleaned.lower(), f"{cleaned.lower()}-{cleaned.upper()}")


def _vertex_gemini_translate(
    text: str,
    source_language: str,
    target_language: str,
    *,
    model: str = DEFAULT_TRANSLATION_MODEL,
    project_id: str | None = None,
) -> str | None:
    """Translate one turn via Vertex AI Gemini ``gemini-3.8-flash`` (``location='global'``, ``thinking_budget=0``)."""

    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    resolved_project = (
        project_id
        or os.environ.get("GOOGLE_CLOUD_PROJECT")
        or os.environ.get("GCP_PROJECT_ID")
        or ""
    ).strip()
    if not resolved_project:
        return None
    try:
        from google import genai
        from google.genai import types  # type: ignore[import-untyped]

        location = "global" if model.startswith(("gemini-3", "gemini-4")) else "global"
        client = genai.Client(vertexai=True, project=resolved_project, location=location)
        prompt = (
            f"Translate the following contact center message from {source_language} to {target_language}. "
            f"If the message is already in {target_language}, return it unchanged. "
            "Return ONLY the natural translated text with no quotes, prefix, or explanation:\n\n"
            f"{text}"
        )
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.0,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        )
        translated = (response.text or "").strip()
        if len(translated) >= 2 and translated[0] == translated[-1] and translated[0] in {'"', "'"}:
            translated = translated[1:-1].strip()
        if translated and translated.lower() != text.strip().lower():
            return translated
    except Exception:
        _LOGGER.debug("Vertex AI Gemini translation unavailable; falling back", exc_info=True)
    return None


def _lexicon_or_offline_translate(
    text: str,
    *,
    to_english: bool,
    source_language: str,
    target_language: str,
    offline_tag_fallback: bool = True,
) -> str:
    normalized = " ".join(text.strip().lower().split()).rstrip(".!")
    phrases = _ES_TO_EN_PHRASES if to_english else _EN_TO_ES_PHRASES
    for src, dst in phrases:
        src_clean = src.rstrip(".!?")
        if normalized == src_clean or src_clean in normalized:
            return dst
    if to_english and is_clearly_english(text):
        return ""
    if offline_tag_fallback:
        short_target = target_language.split("-", 1)[0].upper() or ("EN" if to_english else "ES")
        return f"[{short_target}] {text.strip()}"
    return ""


def translate_turn_payload(
    text: str,
    role: Literal["END_USER", "HUMAN_AGENT", "caller", "agent"] = "END_USER",
    *,
    customer_language: str = "es-US",
    agent_language: str = "en-US",
    gemini_translator: GeminiTranslatorFn | None = None,
    model: str = DEFAULT_TRANSLATION_MODEL,
    project_id: str | None = None,
) -> dict[str, str]:
    """Translate a single utterance strictly according to speaker role."""

    cleaned = (text or "").strip()[:4000]
    if not cleaned:
        return {}
    is_caller = role in {"END_USER", "caller"}
    cust_lang = _normalize_customer_language(customer_language)
    ag_lang = (agent_language or "en-US").strip() or "en-US"

    if is_caller:
        if is_clearly_english(cleaned):
            return {}
        source_language = cust_lang
        target_language = ag_lang
    else:
        source_language = ag_lang
        target_language = cust_lang

    translator = gemini_translator or (
        lambda t, src, dst: _vertex_gemini_translate(
            t, src, dst, model=model, project_id=project_id
        )
    )
    translated = translator(cleaned, source_language, target_language)
    if not translated or translated.strip().lower() == cleaned.lower():
        translated = _lexicon_or_offline_translate(
            cleaned,
            to_english=is_caller,
            source_language=source_language,
            target_language=target_language,
        )
    if not translated or translated.strip().lower() == cleaned.lower():
        return {}
    return {
        "translatedText": translated[:4000],
        "sourceLanguage": source_language,
        "targetLanguage": target_language,
    }


def extract_inline_suggestion_translation(
    suggestion_results: Sequence[Mapping[str, Any]],
    *,
    role: Literal["caller", "agent"],
    customer_language: str = "es-US",
) -> dict[str, str] | None:
    """Extract a native ``TranslationContext`` result from ``AnalyzeContent`` suggestion results."""

    default_target = "en-US" if role == "caller" else _normalize_customer_language(customer_language)
    default_source = _normalize_customer_language(customer_language) if role == "caller" else "en-US"
    for entry in suggestion_results:
        if not isinstance(entry, Mapping):
            continue
        gen_resp = entry.get("generateSuggestionsResponse")
        if not isinstance(gen_resp, Mapping):
            continue
        parsed = normalize_translation_response(gen_resp, default_target_language=default_target)
        if parsed:
            first = parsed[0]
            return {
                "translatedText": first["translatedText"][:4000],
                "sourceLanguage": first.get("sourceLanguage") or default_source,
                "targetLanguage": first.get("targetLanguage") or default_target,
            }
    return None


class TranslationStateRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool = False
    customer_language: str = "es-US"
    agent_language: str = "en-US"
    profile_has_translation: bool = False

    def to_api_dict(self, *, call_id: str | None = None) -> dict[str, Any]:
        return {
            "callId": call_id,
            "enabled": self.enabled,
            "customerLanguage": self.customer_language,
            "agentLanguage": self.agent_language,
            "profileHasTranslation": self.profile_has_translation,
            "model": DEFAULT_TRANSLATION_MODEL,
        }


class LiveTranslationService:
    """Per-call and default translation state, wire relay, and durable event emitter."""

    def __init__(
        self,
        backend: DocumentBackend,
        *,
        event_log_factory: Callable[[str], EventLog],
        namespace: str = "demo-console",
        model: str = DEFAULT_TRANSLATION_MODEL,
        project_id: str | None = None,
        gemini_translator: GeminiTranslatorFn | None = None,
        voice_language_setter: VoiceLanguageSetter | None = None,
    ) -> None:
        self._backend = backend
        self._event_log_factory = event_log_factory
        self._root = f"namespaces/{namespace}/translation"
        self._model = model
        self._project_id = project_id
        self._gemini_translator = gemini_translator
        self._voice_language_setter = voice_language_setter
        self._cache: dict[tuple[str, str, str], dict[str, str]] = {}

    def bind_voice_language_setter(self, setter: VoiceLanguageSetter | None) -> None:
        self._voice_language_setter = setter

    def _path(self, call_id: str | None) -> str:
        key = (call_id or "").strip() or "default"
        safe = re.sub(r"[^A-Za-z0-9_.:-]", "_", key)[:128] or "default"
        return f"{self._root}/{safe}"

    def get_state(self, call_id: str | None = None) -> TranslationStateRecord:
        if call_id:
            specific = self._backend.get(self._path(call_id))
            if specific is not None:
                return TranslationStateRecord.model_validate(specific)
        default_doc = self._backend.get(self._path(None))
        if default_doc is not None:
            return TranslationStateRecord.model_validate(default_doc)
        return TranslationStateRecord()

    def is_enabled(self, call_id: str | None = None) -> bool:
        return self.get_state(call_id).enabled

    async def set_state(
        self,
        *,
        call_id: str | None = None,
        enabled: bool,
        customer_language: str | None = None,
        agent_language: str = "en-US",
        profile_has_translation: bool | None = None,
    ) -> TranslationStateRecord:
        current = self.get_state(call_id)
        updated = TranslationStateRecord(
            enabled=bool(enabled),
            customer_language=(
                _normalize_customer_language(customer_language)
                if customer_language is not None
                else current.customer_language
            ),
            agent_language=(agent_language or current.agent_language or "en-US").strip(),
            profile_has_translation=(
                bool(profile_has_translation)
                if profile_has_translation is not None
                else current.profile_has_translation
            ),
        )
        self._backend.set(self._path(call_id), updated.model_dump(mode="json"))
        if call_id is not None:
            # Keep default in sync when operator toggles active call translation
            self._backend.set(self._path(None), updated.model_dump(mode="json"))
            if updated.enabled:
                await asyncio.to_thread(self._backfill_existing_turns, call_id, updated)
            if self._voice_language_setter is not None:
                target_stt = updated.customer_language if updated.enabled else "en-US"
                try:
                    await self._voice_language_setter(call_id, target_stt)
                except Exception:
                    _LOGGER.debug("Voice STT language update skipped for %s", call_id, exc_info=True)
        return updated

    def translate_text(
        self,
        text: str,
        *,
        role: Literal["caller", "agent"],
        customer_language: str,
        agent_language: str = "en-US",
    ) -> dict[str, str]:
        cache_key = (text.strip(), role, customer_language)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return dict(cached)
        result = translate_turn_payload(
            text,
            "END_USER" if role == "caller" else "HUMAN_AGENT",
            customer_language=customer_language,
            agent_language=agent_language,
            gemini_translator=self._gemini_translator,
            model=self._model,
            project_id=self._project_id,
        )
        if result:
            self._cache[cache_key] = dict(result)
        return result

    def prepare_wire_turn(
        self,
        *,
        call_id: str,
        role: Literal["caller", "agent"],
        text: str,
    ) -> tuple[str, str, dict[str, str] | None]:
        """Return ``(wire_text, language_code, pre_translated)`` for provider ``send_human_message``."""

        state = self.get_state(call_id)
        if not state.enabled or role != "caller":
            return text, "en-US", None
        if state.profile_has_translation:
            if is_clearly_english(text):
                return text, "en-US", None
            return text, state.customer_language, None
        translated = self.translate_text(
            text,
            role="caller",
            customer_language=state.customer_language,
            agent_language=state.agent_language,
        )
        translated_text = str(translated.get("translatedText") or "").strip()
        if not translated_text or translated_text.lower() == text.strip().lower():
            return text, "en-US", None
        return translated_text, "en-US", translated

    def emit_turn_translation(
        self,
        *,
        call_id: str,
        message_id: str,
        role: Literal["caller", "agent"],
        text: str,
        pre_translated: dict[str, str] | None = None,
        suggestion_results: Sequence[Mapping[str, Any]] = (),
    ) -> TranslationEventPayload | None:
        """Append a ``translation`` event to ``call_id``'s ``EventLog`` if enabled and not yet emitted."""

        state = self.get_state(call_id)
        if not state.enabled:
            return None

        log = self._event_log_factory(call_id)
        existing = log.replay(after_sequence=0)
        if any(
            isinstance(ev.payload, TranslationEventPayload) and ev.payload.message_id == message_id
            for ev in existing
        ):
            return None

        resolved = extract_inline_suggestion_translation(
            suggestion_results,
            role=role,
            customer_language=state.customer_language,
        )
        if resolved is None:
            resolved = pre_translated
        if resolved is None:
            resolved = self.translate_text(
                text,
                role=role,
                customer_language=state.customer_language,
                agent_language=state.agent_language,
            )
        translated_text = str((resolved or {}).get("translatedText") or "").strip()
        if not translated_text or translated_text.lower() == text.strip().lower():
            return None

        payload = TranslationEventPayload(
            message_id=message_id,
            original_text=text[:4000],
            translated_text=translated_text[:4000],
            source_language=resolved.get("sourceLanguage"),
            target_language=resolved.get("targetLanguage")
            or ("en-US" if role == "caller" else state.customer_language),
            author_role="end_user" if role == "caller" else "human_agent",
        )
        log.append("translation", payload, visible_to=_BOTH_AUDIENCES)
        return payload

    async def on_voice_final_transcript(
        self,
        call_id: str,
        role: Literal["caller", "agent"],
        message_id: str,
        text: str,
    ) -> None:
        if not self.is_enabled(call_id):
            return
        await asyncio.to_thread(
            self.emit_turn_translation,
            call_id=call_id,
            message_id=message_id,
            role=role,
            text=text,
        )

    def _backfill_existing_turns(self, call_id: str, state: TranslationStateRecord) -> None:
        log = self._event_log_factory(call_id)
        events = log.replay(after_sequence=0)
        translated_ids = {
            ev.payload.message_id
            for ev in events
            if isinstance(ev.payload, TranslationEventPayload) and ev.payload.message_id
        }
        for ev in events:
            if not isinstance(ev.payload, HumanMessageEventPayload):
                continue
            mid = ev.payload.message_id
            if not mid or mid in translated_ids:
                continue
            role: Literal["caller", "agent"] = (
                "caller" if ev.payload.author_role == "end_user" else "agent"
            )
            tx = self.translate_text(
                ev.payload.text,
                role=role,
                customer_language=state.customer_language,
                agent_language=state.agent_language,
            )
            translated_text = str(tx.get("translatedText") or "").strip()
            if not translated_text:
                continue
            payload = TranslationEventPayload(
                message_id=mid,
                original_text=ev.payload.text[:4000],
                translated_text=translated_text[:4000],
                source_language=tx.get("sourceLanguage"),
                target_language=tx.get("targetLanguage")
                or ("en-US" if role == "caller" else state.customer_language),
                author_role=ev.payload.author_role,
            )
            log.append("translation", payload, visible_to=_BOTH_AUDIENCES)
            translated_ids.add(mid)


class TranslationUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    call_id: str | None = Field(default=None, max_length=128)
    session_id: str | None = Field(default=None, max_length=128)
    enabled: bool = True
    customer_language: str | None = Field(default=None, max_length=35)
    agent_language: str = Field(default="en-US", max_length=35)
    profile_has_translation: bool | None = None

    def resolved_call_id(self) -> str | None:
        val = (self.call_id or self.session_id or "").strip()
        return val or None


class TranslationPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    text: str = Field(min_length=1, max_length=4000)
    role: Literal["caller", "agent", "END_USER", "HUMAN_AGENT"] = "agent"
    customer_language: str = Field(default="es-US", max_length=35)
    agent_language: str = Field(default="en-US", max_length=35)


def build_translation_router(service: LiveTranslationService) -> APIRouter:
    router = APIRouter(prefix="/api/v1/translation", tags=["translation"])

    @router.get("")
    async def get_translation_state(callId: str | None = None, sessionId: str | None = None) -> dict[str, Any]:
        target = (callId or sessionId or "").strip() or None
        return service.get_state(target).to_api_dict(call_id=target)

    @router.post("")
    async def update_translation_state(body: TranslationUpdateRequest) -> dict[str, Any]:
        target = body.resolved_call_id()
        updated = await service.set_state(
            call_id=target,
            enabled=body.enabled,
            customer_language=body.customer_language,
            agent_language=body.agent_language,
            profile_has_translation=body.profile_has_translation,
        )
        return updated.to_api_dict(call_id=target)

    @router.post("/preview")
    async def preview_translation(body: TranslationPreviewRequest) -> dict[str, Any]:
        role: Literal["caller", "agent"] = (
            "caller" if body.role in {"caller", "END_USER"} else "agent"
        )
        tx = await asyncio.to_thread(
            service.translate_text,
            body.text,
            role=role,
            customer_language=_normalize_customer_language(body.customer_language),
            agent_language=body.agent_language,
        )
        return {
            "ok": bool(tx),
            "translatedText": tx.get("translatedText", ""),
            "sourceLanguage": tx.get("sourceLanguage"),
            "targetLanguage": tx.get("targetLanguage"),
        }

    return router
