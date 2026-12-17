"""Strip Composite V1 ([square]) and V2 (<angle>) inline TTS delivery tags from display text."""

from __future__ import annotations

import re

_TTS_INLINE_TAG_RE = re.compile(
    r"(?:<\s*(?:warm|calm|empathetic|positive|breath|heavy breath|exhales|pant|sigh|"
    r"laugh|chuckle|giggle|snicker|cackle|gasp|cough|sneeze|throat-clearing|throat clear|"
    r"snort|tsk|argh|sob|cry|whimper|groan|yawn|pause|short pause|long pause)\s*>"
    r"|\[\s*(?:whispers|sigh|chuckles|gasp|exhales|clears throat|slow|fast|"
    r"confusion|seriousness|deadpan|excitement|celebratory|pause|short pause|long pause)\s*\])",
    re.IGNORECASE,
)
_TTS_TAG_SPAN_RE = re.compile(rf"(?:\s*{_TTS_INLINE_TAG_RE.pattern}\s*)+", re.IGNORECASE)


def strip_tts_inline_tags(text: str, *, after_nonspace_text: bool = False) -> str:
    """Strip Composite V2 (<angle>) and V1 ([square]) inline TTS acoustic/tone tags."""
    if not text:
        return text
    if not _TTS_INLINE_TAG_RE.search(text):
        if after_nonspace_text and not text[0].isspace() and text[0] not in ".,!?;:)]}":
            return f" {text}"
        return text

    def _repl(match: re.Match[str]) -> str:
        at_start = match.start() == 0
        at_end = match.end() == len(text)
        if at_start and at_end:
            return ""
        if at_start:
            return " " if after_nonspace_text else ""
        if at_end:
            return " " if match.group(0).endswith((" ", "\t", "\n")) else ""
        return "" if text[match.end()] in ".,!?;:)]}" else " "

    cleaned = _TTS_TAG_SPAN_RE.sub(_repl, text)
    if (
        cleaned
        and after_nonspace_text
        and not cleaned[0].isspace()
        and cleaned[0] not in ".,!?;:)]}"
    ):
        return f" {cleaned}"
    return cleaned


__all__ = ["strip_tts_inline_tags"]
