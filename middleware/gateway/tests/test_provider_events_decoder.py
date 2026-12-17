"""The configured provider ingress accepts bounded JSON objects only."""

from __future__ import annotations

import base64
import json

import pytest

from companion_gateway.provider_events.decoder import decode_provider_event
from companion_gateway.provider_events.models import ProviderEventKind, ProviderIngressError, PubSubEnvelope


def _encoded(value: object) -> str:
    return base64.b64encode(json.dumps(value).encode()).decode()


def _envelope(data: str, **message_overrides: object) -> PubSubEnvelope:
    message: dict[str, object] = {
        "data": data,
        "messageId": "provider-event-001",
        "publishTime": "2026-08-29T12:00:00Z",
        "attributes": {"source": "agent-assist"},
        "orderingKey": "ignored-google-field",
    }
    message.update(message_overrides)
    return PubSubEnvelope.model_validate(
        {
            "message": message,
            "subscription": "projects/demo/subscriptions/agent-assist-events",
            "deliveryAttempt": 2,
        }
    )


@pytest.mark.parametrize("kind", ["conversation", "suggestion"])
def test_decoder_preserves_kind_and_bounded_delivery_metadata(kind: ProviderEventKind) -> None:
    decoded = decode_provider_event(_envelope(_encoded({"conversation": "opaque-provider-value"})), kind)

    assert decoded.kind == kind
    assert decoded.message_id == "provider-event-001"
    assert decoded.publish_time == "2026-08-29T12:00:00Z"
    assert decoded.subscription == "projects/demo/subscriptions/agent-assist-events"
    assert decoded.attributes == {"source": "agent-assist"}
    assert decoded.payload == {"conversation": "opaque-provider-value"}


@pytest.mark.parametrize(
    "data",
    [
        "not-base64!",
        base64.b64encode(b"\x0a\x03abc").decode(),
        _encoded([{"not": "an object"}]),
        base64.b64encode(b'{"broken":').decode(),
        base64.b64encode(b'{"value": NaN}').decode(),
    ],
)
def test_decoder_rejects_invalid_non_json_protobuf_and_non_object_payloads(data: str) -> None:
    with pytest.raises(ProviderIngressError) as captured:
        decode_provider_event(_envelope(data), "conversation")

    assert captured.value.status_code == 400
    assert captured.value.code == "INVALID_PROVIDER_EVENT"


def test_decoder_rejects_payloads_beyond_the_nesting_limit() -> None:
    value: object = "leaf"
    for _ in range(40):
        value = {"nested": value}

    with pytest.raises(ProviderIngressError) as captured:
        decode_provider_event(_envelope(_encoded(value)), "suggestion")

    assert captured.value.code == "INVALID_PROVIDER_EVENT"


@pytest.mark.parametrize(
    "message_overrides",
    [
        {"messageId": ""},
        {"messageId": "m" * 257},
        {"publishTime": "t" * 101},
        {"attributes": {f"key-{index}": "value" for index in range(101)}},
        {"attributes": {"k" * 257: "value"}},
        {"attributes": {"key": "v" * 1025}},
    ],
)
def test_pubsub_envelope_bounds_google_delivery_metadata(
    message_overrides: dict[str, object],
) -> None:
    with pytest.raises(ValueError):
        _envelope(_encoded({"event": "bounded"}), **message_overrides)


def test_pubsub_envelope_bounds_subscription_and_encoded_data() -> None:
    with pytest.raises(ValueError):
        PubSubEnvelope.model_validate(
            {
                "message": {"data": "a" * 1_398_105, "messageId": "event-1"},
                "subscription": "s" * 1_025,
            }
        )
