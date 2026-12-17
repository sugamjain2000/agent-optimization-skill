"""Summarization v5.0 and native Dialogflow Translation Generator normalization."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from companion_gateway.events.models import SummaryEventPayload, TranslationEventPayload

_PROFILE_RESOURCE_ID = r"[A-Za-z0-9_.:-]{1,128}"
_PROVIDER_RESOURCE_IN_TEXT = re.compile(
    r"projects/[A-Za-z0-9][A-Za-z0-9._:-]{0,127}/locations/"
    r"[a-z0-9][a-z0-9-]{0,62}/(?:"
    rf"conversationProfiles/{_PROFILE_RESOURCE_ID}|"
    r"(?:conversations|participants|messages|answerRecords|apps|tools)/"
    r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,500})"
)
_MAX_COLLECTION_SCAN = 200
_MAX_SUMMARY_SECTIONS = 100
_MAX_TRANSLATIONS = 20


def _mapping(value: object) -> Mapping[str, Any] | None:
    return value if isinstance(value, Mapping) else None


def _sequence(value: object) -> Sequence[object]:
    return value if isinstance(value, list) else ()


def _text(value: object, maximum: int) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = _PROVIDER_RESOURCE_IN_TEXT.sub("[provider resource]", value.strip())
    return normalized[:maximum] if normalized else None


def _identity(prefix: str, value: Mapping[str, Any]) -> str:
    canonical = json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    return f"{prefix}-{hashlib.sha256(canonical.encode()).hexdigest()[:48]}"


def _summary_display_value(section: str, value: str) -> str:
    """Map Summarization v5.0 single-letter codes onto human-readable labels."""
    normalized_section = section.strip().lower()
    compact = value.strip().upper()
    if normalized_section == "resolution":
        return {
            "Y": "Resolved",
            "P": "Partially resolved",
            "N": "Not resolved",
        }.get(compact, value)
    if normalized_section == "customer_satisfaction":
        return {
            "S": "Satisfied",
            "P": "Positive",
            "N": "Neutral",
            "D": "Dissatisfied",
        }.get(compact, value)
    return value


def normalize_summary_response(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Flatten native generator summary sections (including Summarization v5.0) into structured fields."""
    sections: list[dict[str, str]] = []
    for raw_answer in _sequence(payload.get("generatorSuggestionAnswers"))[:_MAX_COLLECTION_SCAN]:
        answer = _mapping(raw_answer)
        generator = _mapping(answer.get("generatorSuggestion")) if answer is not None else None
        summary = _mapping(generator.get("summarySuggestion")) if generator is not None else None
        for raw_item in _sequence(summary.get("summarySections") if summary else None)[
            :_MAX_COLLECTION_SCAN
        ]:
            item = _mapping(raw_item)
            if item is None:
                continue
            key = _text(item.get("section"), 200)
            text = _text(item.get("summary"), 16_000)
            if key is not None and text is not None:
                sections.append(
                    {
                        "section": key,
                        "summary": _summary_display_value(key, text)[:16_000],
                    }
                )
            if len(sections) == _MAX_SUMMARY_SECTIONS:
                break
        if len(sections) == _MAX_SUMMARY_SECTIONS:
            break

    by_key = {item["section"].lower(): item["summary"] for item in sections}
    entities = [
        item["summary"]
        for item in sections
        if item["section"].lower().startswith("entities/") or item["section"].lower() == "entities"
    ]
    return {
        "source": "agent-assist",
        "sections": sections,
        "situation": by_key.get("situation", ""),
        "action": by_key.get("action", ""),
        "outcome": by_key.get("result", ""),
        "resolution": by_key.get("resolution", ""),
        "customerSatisfaction": by_key.get("customer_satisfaction", ""),
        "entities": entities,
        "summary": "\n".join(f"{item['section']}: {item['summary']}" for item in sections),
    }


def normalize_provider_summary(payload: Mapping[str, Any]) -> SummaryEventPayload | None:
    """Project the configured generator response into the bounded Kit SummaryEventPayload."""
    normalized = normalize_summary_response(payload)
    sections: dict[str, str] = {}
    for item in normalized["sections"][:_MAX_SUMMARY_SECTIONS]:
        key = item["section"]
        value = item["summary"]
        if key in sections and sections[key] != value:
            sections[key] = f"{sections[key]}, {value}"[:16_000]
        else:
            sections[key] = value
    if not sections:
        return None
    semantic = {"sections": sections, "generator": "agent-assist"}
    return SummaryEventPayload(
        summary_id=_identity("summary", semantic),
        sections=sections,
        generator="agent-assist",
    )


def _extract_message_text_and_lang(raw: Any) -> tuple[str | None, str | None]:
    if isinstance(raw, Mapping):
        text = _text(
            raw.get("text") or raw.get("translatedText") or raw.get("content"),
            4_000,
        )
        lang = _text(
            raw.get("languageCode")
            or raw.get("targetLanguageCode")
            or raw.get("sourceLanguageCode"),
            35,
        )
        return text, lang
    if isinstance(raw, str):
        return _text(raw, 4_000), None
    return None, None


def normalize_translation_response(
    payload: Mapping[str, Any],
    *,
    default_target_language: str = "es-ES",
) -> list[dict[str, str]]:
    """Extract native Dialogflow Translation Generator items from generateSuggestionsResponse."""
    fallback_target = _text(default_target_language, 35) or "es-ES"
    translations: list[dict[str, str]] = []
    candidate_answers: list[object] = list(_sequence(payload.get("generatorSuggestionAnswers"))[:_MAX_COLLECTION_SCAN])
    if not candidate_answers:
        if isinstance(payload.get("generatorSuggestion"), Mapping):
            candidate_answers.append({"generatorSuggestion": payload["generatorSuggestion"]})
        elif isinstance(payload.get("translationSuggestion"), Mapping):
            candidate_answers.append({"generatorSuggestion": {"translationSuggestion": payload["translationSuggestion"]}})
    for raw_answer in candidate_answers:
        answer = _mapping(raw_answer)
        if answer is None:
            continue
        suggestion = _mapping(answer.get("generatorSuggestion"))
        if suggestion is None:
            continue
        translation = _mapping(suggestion.get("translationSuggestion"))
        if translation is None:
            continue
        msg_text, msg_lang = _extract_message_text_and_lang(translation.get("translatedMessage"))
        translated_text = msg_text or _text(
            translation.get("translatedText")
            or translation.get("translation")
            or translation.get("text"),
            4_000,
        )
        if not translated_text:
            continue
        target_language = (
            msg_lang
            or _text(
                translation.get("targetLanguageCode") or translation.get("targetLanguage"),
                35,
            )
            or fallback_target
        )
        orig_text, orig_lang = _extract_message_text_and_lang(translation.get("originalMessage"))
        source_language = orig_lang or _text(
            translation.get("sourceLanguageCode") or translation.get("sourceLanguage"),
            35,
        )
        original_text = orig_text or _text(translation.get("originalText"), 4_000)
        item: dict[str, str] = {
            "translatedText": translated_text,
            "targetLanguage": target_language,
        }
        if source_language is not None:
            item["sourceLanguage"] = source_language
        if original_text is not None:
            item["originalText"] = original_text
        translations.append(item)
        if len(translations) == _MAX_TRANSLATIONS:
            break
    return translations


def extract_translation_result(payload: Mapping[str, Any]) -> str | None:
    """Extract a single translated text string from a translation suggestion or generator response."""
    if not isinstance(payload, Mapping):
        return None
    if "generatorSuggestionAnswers" in payload:
        items = normalize_translation_response(payload)
        if items:
            joined = " ".join(
                item["translatedText"] for item in items if item.get("translatedText")
            ).strip()
            return joined[:4_000] if joined else None
        return None
    nested = payload.get("translationSuggestion")
    target = nested if isinstance(nested, Mapping) else payload
    text, _ = _extract_message_text_and_lang(
        target.get("translatedMessage")
        or target.get("translatedText")
        or target.get("translation")
        or target.get("text")
    )
    return text


def normalize_provider_translations(
    payload: Mapping[str, Any],
    *,
    message_hint: str | None = None,
    author_role: str | None = None,
    default_target_language: str = "es-ES",
) -> list[TranslationEventPayload]:
    """Project native Dialogflow Translation Generator payloads into TranslationEventPayloads."""
    items = normalize_translation_response(payload, default_target_language=default_target_language)
    valid_role = (
        author_role
        if author_role in {"end_user", "human_agent", "automated_agent"}
        else None
    )
    out: list[TranslationEventPayload] = []
    for item in items[:_MAX_TRANSLATIONS]:
        translated_text = item.get("translatedText")
        target_language = item.get("targetLanguage")
        if not translated_text or not target_language:
            continue
        out.append(
            TranslationEventPayload(
                message_id=message_hint,
                original_text=item.get("originalText"),
                translated_text=translated_text,
                source_language=item.get("sourceLanguage"),
                target_language=target_language,
                author_role=valid_role,  # type: ignore[arg-type]
            )
        )
    return out


__all__ = [
    "extract_translation_result",
    "normalize_provider_summary",
    "normalize_provider_translations",
    "normalize_summary_response",
    "normalize_translation_response",
]
