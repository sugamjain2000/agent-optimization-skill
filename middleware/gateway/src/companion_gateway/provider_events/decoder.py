"""Decode only bounded JSON-object provider events."""

from __future__ import annotations

import base64
import binascii
import json
from typing import Any

from companion_gateway.provider_events.models import (
    DecodedProviderEvent,
    ProviderEventKind,
    ProviderIngressError,
    PubSubEnvelope,
)

_MAX_RAW_BYTES = 1_048_576
_MAX_DEPTH = 32
_MAX_NODES = 20_000
_MAX_KEY_LENGTH = 1_024


def _invalid() -> ProviderIngressError:
    return ProviderIngressError(
        400,
        "INVALID_PROVIDER_EVENT",
        "Provider event payload is invalid.",
    )


def _reject_constant(value: str) -> None:
    del value
    raise ValueError("non-finite JSON number")


def _validate_shape(root: dict[str, Any]) -> None:
    pending: list[tuple[object, int]] = [(root, 1)]
    nodes = 0
    while pending:
        value, depth = pending.pop()
        nodes += 1
        if nodes > _MAX_NODES or depth > _MAX_DEPTH:
            raise _invalid()
        if isinstance(value, dict):
            if any(not isinstance(key, str) or len(key) > _MAX_KEY_LENGTH for key in value):
                raise _invalid()
            pending.extend((child, depth + 1) for child in value.values())
        elif isinstance(value, list):
            pending.extend((child, depth + 1) for child in value)


def decode_provider_event(
    envelope: PubSubEnvelope,
    kind: ProviderEventKind,
) -> DecodedProviderEvent:
    """Decode authenticated Pub/Sub data without protobuf fallback or inference."""

    try:
        raw = base64.b64decode(envelope.message.data, validate=True)
    except (binascii.Error, ValueError):
        raise _invalid() from None
    if not raw or len(raw) > _MAX_RAW_BYTES:
        raise _invalid()
    try:
        value = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError):
        raise _invalid() from None
    if not isinstance(value, dict):
        raise _invalid()
    _validate_shape(value)
    return DecodedProviderEvent(
        kind=kind,
        message_id=envelope.message.message_id,
        publish_time=envelope.message.publish_time,
        subscription=envelope.subscription,
        attributes=dict(envelope.message.attributes),
        payload=value,
    )
